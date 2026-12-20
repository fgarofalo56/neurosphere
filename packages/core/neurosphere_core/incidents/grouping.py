"""Grouping: one open incident per (rule, subject), repeats on its timeline (PRP-132 item 1).

:func:`open_or_append` is the only way the evaluator writes an incident:

1. The (rule, subject) group document is the claim. Absent: it is CREATED (create-only) pointing
   at incident ``inc-<key>-1``; two evaluators racing both try, one wins, the loser re-reads.
2. The group's current incident is missing (a crash after the claim): it is created now, with
   the same deterministic id, so a retry repairs the gap instead of opening a second incident.
3. The current incident is active: signals not yet counted (their dedup keys are not in the
   incident's ``seen_keys``) raise ``signal_count``, move ``last_signal_at`` and append
   ``signal_repeated`` entries: one per repeat up to 50, then one summary entry whose
   ``repeat_count`` keeps the running count. The replace is ETag-conditional and retried on a
   conflict (a person may be acknowledging it at the same moment).
4. The current incident is resolved or closed: nothing happens until ``cooldown_minutes`` after
   ``resolved_at``. After that, signals observed after the resolve open the next incident: the
   group is advanced under its ETag (the loser of a race re-reads) and the new incident names
   the previous one in ``previous_incident_id``.

Every incident is created in the RULE's domain partition: the evaluator only passes signals whose
domain is the rule's domain (an incident's domain is its subject's domain). A person resolves;
:func:`mark_cleared` only records ``signal_cleared`` when the source stopped reporting.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from neurosphere_core.errors import StaleVersionError
from neurosphere_core.incidents.models import (
    ACTIVE_STATUSES,
    DEFAULT_COOLDOWN_MINUTES,
    DOCUMENT_EXISTS,
    MAX_AFFECTED,
    MAX_LINKS,
    MAX_REPEAT_ENTRIES,
    SCHEMA_VERSION,
    AlertRule,
    AlertSignal,
    Incident,
    IncidentTimelineEntry,
    StoredGroup,
    StoredIncident,
    format_ts,
    group_key,
    incident_id_for,
    max_severity,
    parse_ts,
)
from neurosphere_core.incidents.store import IncidentStore

__all__ = [
    "GroupOutcome",
    "build_entry",
    "incident_title",
    "mark_cleared",
    "open_or_append",
    "with_changes",
]

_ATTEMPTS: Final = 4
_SOURCE_LABELS: Final = {
    "policy_violation": "Policy violation alert",
    "budget_threshold": "Budget threshold alert",
    "recommendation": "Anomaly alert",
    "control_failure": "Control evidence alert",
}

OutcomeKind = Literal["opened", "appended", "unchanged", "cooldown", "raced"]


@dataclass(frozen=True, slots=True)
class GroupOutcome:
    kind: OutcomeKind
    stored: StoredIncident | None = None


def with_changes(incident: Incident, **changes: object) -> Incident:
    """A validated copy of ``incident`` with ``changes`` (JSON values)."""
    return Incident.model_validate({**incident.model_dump(mode="json"), **changes})


def incident_title(source: str, alert_rule_id: str) -> str:
    """Fixed template: the source label and the rule id. Never an entity title or content."""
    return f"{_SOURCE_LABELS.get(source, 'Alert')} (rule {alert_rule_id})"


def build_entry(
    incident: Incident,
    suffix: str,
    kind: str,
    at: datetime,
    *,
    actor_id: str | None = None,
    status_from: str | None = None,
    status_to: str | None = None,
    ref: str | None = None,
    note: str = "",
    repeat_count: int | None = None,
) -> IncidentTimelineEntry:
    return IncidentTimelineEntry.model_validate(
        {
            "schema_version": SCHEMA_VERSION,
            "entry_id": f"{incident.incident_id.root}:{suffix}",
            "incident_id": incident.incident_id.root,
            "at": format_ts(at),
            "entry_kind": kind,
            "cloud": incident.cloud.root,
            "customer_id": incident.customer_id.root,
            "domain_id": incident.domain_id.root,
            "repeat_count": repeat_count,
            "actor_id": actor_id,
            "status_from": status_from,
            "status_to": status_to,
            "ref": ref,
            "note": note,
        }
    )


def _links(signals: Sequence[AlertSignal]) -> list[dict[str, str]]:
    seen: dict[tuple[str, str], None] = {}
    for signal in signals:
        for kind, ref in signal.evidence:
            seen.setdefault((kind, ref), None)
    return [{"link_kind": k, "ref": r} for k, r in list(seen)[:MAX_LINKS]]


def _affected(rule: AlertRule, subject_id: str | None, signals: Sequence[AlertSignal]) -> list[str]:
    prefix = f"{rule.cloud.root}:{rule.customer_id.root}:"
    ids: dict[str, None] = {}
    if subject_id is not None:
        ids[subject_id] = None
    for signal in signals:
        for entity in signal.affected_entity_ids:
            ids.setdefault(entity, None)
    return [i for i in ids if i.startswith(prefix)][:MAX_AFFECTED]


def _new_incident(
    rule: AlertRule,
    incident_id: str,
    subject_id: str | None,
    signals: Sequence[AlertSignal],
    now: datetime,
    previous: str | None,
) -> Incident:
    last = max(s.observed_at for s in signals)
    return Incident.model_validate(
        {
            "schema_version": SCHEMA_VERSION,
            "incident_id": incident_id,
            "version": 1,
            "cloud": rule.cloud.root,
            "customer_id": rule.customer_id.root,
            "domain_id": rule.domain_id.root,
            "title": incident_title(rule.source, rule.alert_rule_id.root),
            "severity": max_severity(rule.severity.root, *(s.severity for s in signals)),
            "status": "open",
            "owner_id": None,
            "alert_rule_id": rule.alert_rule_id.root,
            "opened_at": format_ts(now),
            "acknowledged_at": None,
            "resolved_at": None,
            "links": _links(signals),
            "affected_entity_ids": _affected(rule, subject_id, signals),
            "ticket_refs": [],
            "correlation_id": f"alert.{incident_id}",
            "subject_id": subject_id,
            "last_signal_at": format_ts(last),
            "signal_count": len(signals),
            "previous_incident_id": previous,
        }
    )


async def _create_incident(
    store: IncidentStore,
    rule: AlertRule,
    group: StoredGroup,
    signals: Sequence[AlertSignal],
    now: datetime,
    previous: str | None,
) -> GroupOutcome:
    incident = _new_incident(rule, group.incident_id, group.subject_id, signals, now, previous)
    try:
        stored = await store.create(
            incident, seen_keys=[s.dedup_key for s in signals], source=rule.source
        )
    except StaleVersionError as exc:
        if exc.reason == DOCUMENT_EXISTS:
            return GroupOutcome("raced")
        raise
    await store.add_entry(build_entry(incident, "opened", "opened", now))
    return GroupOutcome("opened", stored)


def _repeat_entries(
    incident: Incident, first_repeat: int, last_repeat: int, at: datetime, ref: str | None
) -> tuple[list[IncidentTimelineEntry], IncidentTimelineEntry | None]:
    entries = [
        build_entry(incident, f"r{n:04d}", "signal_repeated", at, ref=ref, repeat_count=n)
        for n in range(first_repeat, min(last_repeat, MAX_REPEAT_ENTRIES) + 1)
    ]
    summary = None
    if last_repeat > MAX_REPEAT_ENTRIES:
        summary = build_entry(
            incident, "repeats", "signal_repeated", at, ref=ref, repeat_count=last_repeat
        )
    return entries, summary


async def _append(
    store: IncidentStore, stored: StoredIncident, signals: Sequence[AlertSignal], now: datetime
) -> GroupOutcome:
    current = stored
    for _ in range(_ATTEMPTS):
        seen = set(current.seen_keys)
        fresh = [s for s in signals if s.dedup_key not in seen]
        if not fresh:
            return GroupOutcome("unchanged", current)
        incident = current.incident
        last = max([parse_ts(incident.last_signal_at.root), *(s.observed_at for s in fresh)])
        count = incident.signal_count + len(fresh)
        updated = with_changes(
            incident,
            version=incident.version + 1,
            signal_count=count,
            last_signal_at=format_ts(last),
            severity=max_severity(incident.severity.root, *(s.severity for s in fresh)),
        )
        try:
            replaced = await store.replace(
                current,
                updated,
                if_match=current.etag,
                signal_state="reporting",
                seen_keys=[*current.seen_keys, *(s.dedup_key for s in fresh)],
            )
        except StaleVersionError:
            again = await store.get(
                incident.customer_id.root, incident.domain_id.root, incident.incident_id.root
            )
            if again is None or again.incident.status.root not in ACTIVE_STATUSES:
                return GroupOutcome("raced", again)
            current = again
            continue
        ref = fresh[-1].evidence[0][1] if fresh[-1].evidence else None
        entries, summary = _repeat_entries(updated, incident.signal_count, count - 1, now, ref)
        for entry in entries:
            await store.add_entry(entry)
        if summary is not None:
            await store.put_summary_entry(summary)
        return GroupOutcome("appended", replaced)
    return GroupOutcome("raced", current)


async def open_or_append(
    store: IncidentStore,
    rule: AlertRule,
    subject_id: str | None,
    signals: Sequence[AlertSignal],
    now: datetime,
) -> GroupOutcome:
    """Group ``signals`` (one subject, already filtered to the rule and window; at least
    ``count_threshold`` of them when no incident is active). See the module docstring."""
    if not signals:
        return GroupOutcome("unchanged")
    customer, domain = rule.customer_id.root, rule.domain_id.root
    rule_id = rule.alert_rule_id.root
    key = group_key(rule_id, subject_id)
    threshold = rule.conditions.count_threshold
    cooldown = timedelta(minutes=rule.cooldown_minutes or DEFAULT_COOLDOWN_MINUTES)
    for _ in range(_ATTEMPTS):
        group = await store.get_group(customer, domain, key)
        if group is None:
            if len(signals) < threshold:
                return GroupOutcome("unchanged")
            try:
                group = await store.create_group(
                    customer, domain, key, rule_id, subject_id, incident_id_for(key, 1)
                )
            except StaleVersionError as exc:
                if exc.reason == DOCUMENT_EXISTS:
                    continue
                raise
            return await _create_incident(store, rule, group, signals, now, None)
        current = await store.get(customer, domain, group.incident_id)
        if current is None:
            if len(signals) < threshold:
                return GroupOutcome("unchanged")
            previous = incident_id_for(key, group.sequence - 1) if group.sequence > 1 else None
            return await _create_incident(store, rule, group, signals, now, previous)
        status = current.incident.status.root
        if status in ACTIVE_STATUSES:
            return await _append(store, current, signals, now)
        resolved_at = current.incident.resolved_at
        resolved = parse_ts(resolved_at.root) if resolved_at is not None else now
        if now < resolved + cooldown:
            return GroupOutcome("cooldown", current)
        seen = set(current.seen_keys)
        after = [s for s in signals if s.observed_at > resolved and s.dedup_key not in seen]
        if len(after) < threshold:
            return GroupOutcome("unchanged", current)
        try:
            group = await store.advance_group(group, incident_id_for(key, group.sequence + 1))
        except StaleVersionError:
            continue
        return await _create_incident(
            store, rule, group, after, now, current.incident.incident_id.root
        )
    return GroupOutcome("raced")


async def mark_cleared(store: IncidentStore, stored: StoredIncident, now: datetime) -> bool:
    """Record ``signal_cleared`` once when the source stopped reporting an active incident."""
    if stored.signal_state == "cleared" or stored.incident.status.root not in ACTIVE_STATUSES:
        return False
    incident = stored.incident
    updated = with_changes(incident, version=incident.version + 1)
    try:
        await store.replace(stored, updated, if_match=stored.etag, signal_state="cleared")
    except StaleVersionError:
        return False
    await store.add_entry(
        build_entry(updated, f"c{incident.signal_count:06d}", "signal_cleared", now)
    )
    return True
