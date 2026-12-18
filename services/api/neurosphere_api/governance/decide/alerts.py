"""The server side of the SDK guard's fail-open alert (PRP-114 item 3, acceptance criterion 7).

The guard counts the answers it gave without the service (fail-open) and, on its next successful
call, sends the count in ``X-NS-Guard-Fail-Open``. For an authenticated producer, a positive
count:

1. adds to the producer's ``fail_open_reported`` counter on the status route
   (``GET /api/v1/governance/decide/status``);
2. writes one ``govpolicy.sdk_fail_open_reported`` record on the customer's governance-policy
   chain (actor: the producer's pseudonym; subject: the producer; the count in the detail);
3. publishes one PRP-107 notification of event class ``sdk_guard_fail_open_reported`` in the
   customer-control domain, when a publisher is bound (deduplicated per producer for an hour).

What it cannot see: a guard that never reconnects never reports, so its outage stays invisible
here (runbook "Workload decisions and the SDK guard"). Neither the audit write nor the
notification can fail the decision request: failures are counted and logged by reason code.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Final, Protocol, runtime_checkable

from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_core.audit import AuditContext, AuditRepository, build_after, make_subject
from neurosphere_core.auth.scope.permissions import customer_control_domain_id
from neurosphere_core.governance.policy import governance_policy_chain_id
from neurosphere_core.notifications.models import NotificationEvent

from neurosphere_api.governance.decide.models import MAX_FAIL_OPEN_REPORT, DecideCounters
from neurosphere_api.governance.decide.scope import producer_audit_scope, producer_canonical_id
from neurosphere_api.ingest.auth import ProducerRegistration

__all__ = [
    "EVENT_CLASS",
    "OPERATION_FAIL_OPEN_REPORTED",
    "FailOpenAlerts",
    "NotificationSink",
    "parse_fail_open_header",
]

OPERATION_FAIL_OPEN_REPORTED: Final = "govpolicy.sdk_fail_open_reported"
EVENT_CLASS: Final = "sdk_guard_fail_open_reported"
PRODUCER_ENTITY_TYPE: Final = "ingest_producer"
DEDUP_WINDOW_SECONDS: Final = 3600
_SEVERITY: Final = "medium"
_LINK: Final = "/admin/system"

_log = logging.getLogger("neurosphere_api.governance.decide")


@runtime_checkable
class NotificationSink(Protocol):
    """PRP-107 ``NotificationPublisher.publish`` (only the call this module makes)."""

    async def publish(self, event: NotificationEvent) -> object: ...


def parse_fail_open_header(raw: str | None) -> int:
    """The reported count: a plain decimal 1..``MAX_FAIL_OPEN_REPORT`` (clipped), else 0.

    Anything else (absent, negative, not a number, huge) is ignored, never an error: a guard
    must not lose its decision because of its own report."""
    if raw is None:
        return 0
    text = raw.strip()
    if not text.isdigit() or len(text) > 12:
        return 0
    return min(int(text), MAX_FAIL_OPEN_REPORT)


class FailOpenAlerts:
    """Records fail-open reports (see the module docstring)."""

    def __init__(
        self,
        counters: DecideCounters,
        audit: AuditRepository | None,
        publisher: NotificationSink | None,
    ) -> None:
        self._counters = counters
        self._audit = audit
        self._publisher = publisher

    @property
    def publisher_bound(self) -> bool:
        return self._publisher is not None

    async def report(
        self, producer: ProducerRegistration, count: int, *, correlation_id: str, now: datetime
    ) -> None:
        if count <= 0:
            return
        at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        self._counters.fail_open(
            producer.producer_id, producer.cloud, producer.customer_id, count, at
        )
        _log.warning(
            "governance_decide_sdk_fail_open_reported producer=%s count=%d",
            producer_canonical_id(producer.cloud, producer.customer_id, producer.producer_id),
            count,
        )
        await self._audit_record(producer, count, correlation_id)
        await self._notify(producer, count, correlation_id, now)

    async def _audit_record(
        self, producer: ProducerRegistration, count: int, correlation_id: str
    ) -> None:
        if self._audit is None:
            return
        scope = producer_audit_scope(producer.cloud, producer.customer_id, producer.producer_id)
        subject = make_subject(
            producer_canonical_id(producer.cloud, producer.customer_id, producer.producer_id),
            PRODUCER_ENTITY_TYPE,
            state={
                "operation": OPERATION_FAIL_OPEN_REPORTED,
                "producer_id": producer.producer_id,
                "fail_open_count": count,
            },
        )
        ctx = AuditContext.from_scope(
            scope,
            correlation_id=correlation_id,
            operation=OPERATION_FAIL_OPEN_REPORTED,
            channel="rest",
        )
        try:
            await self._audit.append(
                governance_policy_chain_id(producer.customer_id),
                build_after(
                    ctx, subject, result="succeeded", verified=False, detail=f"count={count}"
                ),
            )
        except Exception as exc:
            self._counters.audit_failures += 1
            _log.warning("governance_decide_audit_failed reason=%s", type(exc).__name__)

    async def _notify(
        self, producer: ProducerRegistration, count: int, correlation_id: str, now: datetime
    ) -> None:
        if self._publisher is None:
            return
        canonical = producer_canonical_id(
            producer.cloud, producer.customer_id, producer.producer_id
        )
        hour = now.strftime("%Y%m%d%H")
        try:
            await self._publisher.publish(
                NotificationEvent(
                    event_class=EVENT_CLASS,
                    customer_id=producer.customer_id,
                    cloud=producer.cloud,
                    domain_id=customer_control_domain_id(producer.cloud, producer.customer_id),
                    subject=TargetRef(canonical_id=canonical, entity_type=PRODUCER_ENTITY_TYPE),
                    title="SDK guard answered without the decision service",
                    severity=_SEVERITY,
                    link=_LINK,
                    correlation_id=correlation_id,
                    dedup_key=f"sdk-guard-fail-open:{canonical}:{hour}",
                    dedup_window_seconds=DEDUP_WINDOW_SECONDS,
                )
            )
        except Exception as exc:
            self._counters.notify_failures += 1
            _log.warning("governance_decide_notify_failed reason=%s", type(exc).__name__)
