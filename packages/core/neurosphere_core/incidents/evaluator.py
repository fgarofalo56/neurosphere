"""Alert-rule evaluation pass (PRP-132 item 3): the body of the ``alerting`` worker tick.

One pass, for the worker's customer:

1. Read the customer's rule documents (at most 250). A document that is not a valid rule is
   skipped with ``alert_rule_malformed`` and the pass goes on; so are a disabled rule
   (``alert_rule_disabled``), a rule of another customer or cloud (``alert_rule_out_of_scope``)
   and a rule whose source is not wired in this worker (``signal_source_not_wired``).
2. Ask the rule's source for its signals (the source reads only the rule's customer and domain
   partition). A source that fails is ``signal_source_unavailable`` for that rule only. A
   source that returns new evaluation state (the control source) writes it under the state
   document's ETag; a worker that loses that write skips the rule this pass (another worker is
   evaluating it).
3. Group the signals by subject (a signal outside the rule's domain never gets here, see
   :mod:`.sources.base`) and :func:`~.grouping.open_or_append` each group.
4. Publish ``incident_opened`` for every active incident of the rule that has not been announced
   yet (just opened, or opened by a pass that crashed before publishing), then mark it announced.
   The dedup key is fixed per incident, so the outbox delivers once.
5. Record ``signal_cleared`` on the rule's active incidents whose subject the source no longer
   reports. Nothing ever resolves an incident here: a person does.

With no rules nothing is read and nothing is written.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final

from neurosphere_core.errors import StaleVersionError
from neurosphere_core.incidents.grouping import mark_cleared, open_or_append
from neurosphere_core.incidents.models import (
    ACTIVE_STATUSES,
    RULE_DISABLED,
    RULE_MALFORMED,
    AlertRule,
    AlertSignal,
    StoredIncident,
)
from neurosphere_core.incidents.notify import Publisher, opened_event
from neurosphere_core.incidents.sources.base import (
    SOURCE_NOT_WIRED,
    SOURCE_UNAVAILABLE,
    SignalSource,
)
from neurosphere_core.incidents.store import IncidentStores, rule_from_row

__all__ = ["RULE_OUT_OF_SCOPE", "AlertEvaluator", "EvaluationReport"]

RULE_OUT_OF_SCOPE: Final = "alert_rule_out_of_scope"
STATE_CONTENDED: Final = "alert_rule_state_contended"
PUBLISH_FAILED: Final = "incident_publish_failed"
_OPENING: Final = frozenset({"open_incident", "notify_and_open_incident"})
_LOG: Final = logging.getLogger("neurosphere.incidents.evaluator")

Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(slots=True)
class EvaluationReport:
    """Counts and reason codes of one pass (never a document or an id list)."""

    at: datetime
    rules: int = 0
    skipped: int = 0
    opened: int = 0
    appended: int = 0
    cleared: int = 0
    published: int = 0
    dropped_signals: int = 0
    reasons: list[str] = field(default_factory=list)

    def skip(self, reason: str) -> None:
        self.skipped += 1
        self.reasons.append(reason)
        _LOG.warning("alert rule skipped", extra={"event": "alerting.skipped", "reason": reason})


class AlertEvaluator:
    def __init__(
        self,
        stores: IncidentStores,
        sources: Mapping[str, SignalSource],
        publisher: Publisher | None,
        *,
        customer_id: str,
        cloud: str,
        clock: Clock = _utc_now,
    ) -> None:
        self._stores = stores
        self._sources = dict(sources)
        self._publisher = publisher
        self._customer = customer_id
        self._cloud = cloud
        self._clock = clock
        self.last_report: EvaluationReport | None = None

    async def tick(self) -> EvaluationReport:
        now = self._clock()
        report = EvaluationReport(at=now)
        rows = await self._stores.rules.list_raw(self._customer)
        for row in rows:
            try:
                rule = rule_from_row(row).rule
            except Exception:
                report.skip(RULE_MALFORMED)
                continue
            if rule.customer_id.root != self._customer or rule.cloud.root != self._cloud:
                report.skip(RULE_OUT_OF_SCOPE)
                continue
            if not rule.enabled:
                report.skip(RULE_DISABLED)
                continue
            source = self._sources.get(rule.source)
            if source is None or rule.on_match not in _OPENING:
                report.skip(SOURCE_NOT_WIRED)
                continue
            report.rules += 1
            await self._rule(rule, source, now, report)
        self.last_report = report
        return report

    async def _rule(
        self, rule: AlertRule, source: SignalSource, now: datetime, report: EvaluationReport
    ) -> None:
        customer, domain = rule.customer_id.root, rule.domain_id.root
        rule_id = rule.alert_rule_id.root
        try:
            state, etag = await self._stores.rules.get_state(customer, domain, rule_id)
            read = await source.read(rule, now, state)
        except Exception as exc:
            report.skip(SOURCE_UNAVAILABLE)
            _LOG.warning(
                "signal source failed",
                extra={"event": "alerting.source_failed", "error": type(exc).__name__},
            )
            return
        report.dropped_signals += read.dropped
        if read.state is not None:
            try:
                await self._stores.rules.put_state(
                    customer, domain, rule_id, read.state, if_match=etag
                )
            except StaleVersionError:
                report.skip(STATE_CONTENDED)
                return
        by_subject: dict[str | None, list[AlertSignal]] = {}
        for signal in read.signals:
            if signal.domain_id != domain or signal.customer_id != customer:
                report.dropped_signals += 1  # defence in depth; the source already checks
                continue
            by_subject.setdefault(signal.subject_id, []).append(signal)
        for subject, signals in by_subject.items():
            outcome = await open_or_append(self._stores.incidents, rule, subject, signals, now)
            if outcome.kind == "opened":
                report.opened += 1
            elif outcome.kind == "appended":
                report.appended += 1
        active = await self._stores.incidents.list_incidents(
            customer,
            domain,
            statuses=tuple(sorted(ACTIVE_STATUSES)),
            alert_rule_id=rule_id,
            limit=200,
        )
        for stored in active:
            if not stored.opened_notified:
                await self._announce(stored, rule, report)
            subject = stored.incident.subject_id
            subject_id = subject.root if subject is not None else None
            if subject_id not in by_subject and await mark_cleared(
                self._stores.incidents, stored, now
            ):
                report.cleared += 1

    async def _announce(
        self, stored: StoredIncident, rule: AlertRule, report: EvaluationReport
    ) -> None:
        incident = stored.incident
        if rule.on_match == "notify_and_open_incident" and self._publisher is not None:
            try:
                created = await self._publisher.publish(opened_event(incident))
            except Exception as exc:
                report.reasons.append(PUBLISH_FAILED)
                _LOG.warning(
                    "incident notification not queued",
                    extra={"event": "alerting.publish_failed", "error": type(exc).__name__},
                )
                return  # retried next pass with the same dedup key
            report.published += len(created) if isinstance(created, list) else 0
        current = stored
        for _ in range(3):
            try:
                await self._stores.incidents.replace(
                    current, current.incident, if_match=current.etag, opened_notified=True
                )
                return
            except StaleVersionError:
                again = await self._stores.incidents.get(
                    incident.customer_id.root, incident.domain_id.root, incident.incident_id.root
                )
                if again is None or again.opened_notified:
                    return
                current = again
