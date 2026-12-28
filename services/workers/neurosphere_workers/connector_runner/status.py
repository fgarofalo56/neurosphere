"""Status writer: one ``connector_status`` document per config (PRP-117).

States ``healthy|degraded|rate_limited|failing|not_built|idle``. Reason codes only: no exception
text, URL or vendor body reaches a document. Unknown coverage and lag stay ``None``. The last
success is carried forward from the previous document. Run results are written under the lease
fence (a runner that lost its lease writes nothing); static states (no run) are written once.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from neurosphere_connector import ConnectorDescriptor, RunResult
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.admin.estate import ConnectorState, ConnectorStatus, ConnectorStatusRepository

from neurosphere_workers.connector_runner.lease import LeaseHandle
from neurosphere_workers.connector_runner.reasons import HARD_FAILURE_REASONS, RATE_LIMITED

__all__ = [
    "FAILING_AFTER",
    "RunOutcome",
    "StatusWriter",
    "classify_failure",
    "classify_result",
    "with_reason",
]

FAILING_AFTER: Final = 3


@dataclass(frozen=True)
class RunOutcome:
    state: ConnectorState
    reason: str | None
    success: bool
    result: RunResult | None = None
    retryable: bool = True  # False: a refusal that waiting does not heal


def classify_result(result: RunResult) -> RunOutcome:
    """A connector that returned: healthy, degraded (partial or a reason) or rate limited."""
    cov = result.coverage
    partial = cov.partial is True or (
        cov.expected_sources is not None
        and cov.answered_sources is not None
        and cov.answered_sources < cov.expected_sources
    )
    if result.reason == RATE_LIMITED:
        return RunOutcome("rate_limited", RATE_LIMITED, False, result)
    if partial or result.reason is not None:
        return RunOutcome("degraded", result.reason, True, result)
    return RunOutcome("healthy", None, True, result)


def with_reason(outcome: RunOutcome, reason: str | None) -> RunOutcome:
    """Degrade a run that would be healthy (or degraded without a reason) with ``reason``.

    A more specific reason, a rate limit or a failure always wins.
    """
    if reason is None or outcome.reason is not None or outcome.state not in ("healthy", "degraded"):
        return outcome
    return RunOutcome("degraded", reason, outcome.success, outcome.result)


def classify_failure(reason: str, consecutive_failures: int, *, hard: bool = False) -> RunOutcome:
    """A connector that raised: hard failures fail at once, others degrade until the third."""
    if reason == RATE_LIMITED:
        return RunOutcome("rate_limited", reason, False)
    failing = hard or reason in HARD_FAILURE_REASONS or consecutive_failures >= FAILING_AFTER
    return RunOutcome("failing" if failing else "degraded", reason, False, retryable=not hard)


class StatusWriter:
    def __init__(
        self,
        repository: ConnectorStatusRepository,
        *,
        customer_id: str,
        cloud: str,
        clock: Callable[[], datetime],
    ) -> None:
        self._repo = repository
        self._customer = customer_id
        self._cloud = cloud
        self._clock = clock

    async def previous(self, config_id: str) -> ConnectorStatus | None:
        return await self._repo.get(self._customer, config_id)

    def _base(
        self, config: ConnectorConfig, descriptor: ConnectorDescriptor | None
    ) -> dict[str, object]:
        kind = config.connector_kind
        return {
            "customer_id": self._customer,
            "cloud": self._cloud,
            "config_id": config.connector_id.root,
            "connector_kind": kind,
            "display_name": descriptor.display_name if descriptor is not None else kind,
            "verification_file": descriptor.verification_file if descriptor is not None else "",
            "updated_at": self._clock(),
        }

    async def static(
        self,
        config: ConnectorConfig,
        descriptor: ConnectorDescriptor | None,
        *,
        state: ConnectorState,
        reason: str,
    ) -> None:
        """A status that needs no run (``not_built``, ``idle``): written only when it changes."""
        previous = await self.previous(config.connector_id.root)
        doc = self._base(config, descriptor)
        doc.update(state=state, reason=reason)
        if state == "not_built" and descriptor is not None:
            doc["not_built_reason"] = descriptor.not_built_reason
        if previous is not None:
            doc.update(
                last_run_at=previous.last_run_at,
                last_success_at=previous.last_success_at,
                resume_watermark=previous.resume_watermark,
            )
        await self._repo.save_static(ConnectorStatus.model_validate(doc))

    async def record(
        self,
        handle: LeaseHandle,
        config: ConnectorConfig,
        descriptor: ConnectorDescriptor,
        outcome: RunOutcome,
        previous: ConnectorStatus | None,
        *,
        failures: int,
    ) -> ConnectorStatus:
        """Write a run's outcome under the lease fence (``LeaseLostError`` when it is gone)."""
        now = self._clock()
        doc = self._base(config, descriptor)
        doc.update(
            state=outcome.state,
            reason=outcome.reason,
            last_run_at=now,
            last_success_at=now if outcome.success else _last_success(previous),
            consecutive_failures=0 if outcome.success else failures,
        )
        # The resume point comes only from a returned RunResult.watermark; a failed run (which
        # includes a failed event flush) and a rate limit without one carry the previous point.
        resume = previous.resume_watermark if previous is not None else None
        if outcome.result is not None and outcome.result.watermark is not None:
            resume = outcome.result.watermark
        doc["resume_watermark"] = resume
        if outcome.result is not None and outcome.state != "rate_limited":
            cov = outcome.result.coverage
            fresh = outcome.result.freshness
            doc.update(
                coverage_expected=cov.expected_sources,
                coverage_answered=cov.answered_sources,
                coverage_partial=cov.partial,
                freshness_lag_ms=fresh.lag_ms,
                freshness_watermark=outcome.result.watermark or fresh.watermark,
            )
        status = ConnectorStatus.model_validate(doc)
        handle.ensure()
        await self._repo.save(status, lease=handle.lease, now=handle.now)
        return status


def _last_success(previous: ConnectorStatus | None) -> datetime | None:
    return previous.last_success_at if previous is not None else None
