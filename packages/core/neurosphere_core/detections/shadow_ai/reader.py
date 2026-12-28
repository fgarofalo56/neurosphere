"""Reader port of the shadow-AI identity rule, and its reader over ``estate_usage`` (PRP-126).

``AiAppObservation`` is one known application on one UTC day, decoded from a usage report the
``entra_shadow_ai`` connector wrote (``codec.py``). Application identifiers and counts only: the
report carries no person identifier, and neither does anything here.

The reader lists the customer's shadow-AI reports of the window (the repository returns at most
500, sorted by id) and keeps the ones of the deployment's cloud. A full page is
``truncated``: what was cut off is unknown, so the rule marks its result partial and never treats
an application as absent.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Final, Protocol, runtime_checkable

from neurosphere_contracts.estate.v1.usage_report import UsageReport

from neurosphere_core.detections.models import ReadStatus
from neurosphere_core.detections.shadow_ai.codec import (
    METRIC_CONSENT_ADMIN,
    METRIC_CONSENT_USER,
    METRIC_SIGN_INS,
    METRIC_USERS,
    REPORT_PREFIX,
    SOURCE_SYSTEM,
    app_id_of,
    parse_report_id,
)

__all__ = [
    "MAX_REPORTS",
    "AiAppObservation",
    "AiAppObservationRead",
    "AiAppObservationReader",
    "Count",
    "UsageReportObservationReader",
    "decode_report",
]

logger = logging.getLogger(__name__)

MAX_REPORTS: Final = 500


@dataclass(frozen=True, slots=True)
class Count:
    """A count as the connector reported it: ``value`` (None = not collected) or, for a small
    group, ``suppressed_below`` (the figure exists and is below this number)."""

    value: int | None = None
    suppressed_below: int | None = None

    @property
    def known(self) -> bool:
        return self.value is not None or self.suppressed_below is not None


@dataclass(frozen=True, slots=True)
class AiAppObservation:
    app_key: str
    app_id: str
    day: date
    users: Count = field(default_factory=Count)
    sign_ins: Count = field(default_factory=Count)
    consent_admin: Count = field(default_factory=Count)
    consent_user: Count = field(default_factory=Count)

    @property
    def signed_in(self) -> bool:
        """True when the day shows at least one sign-in (exact or suppressed small group)."""
        if self.users.suppressed_below is not None:
            return True
        return (self.sign_ins.value or 0) > 0

    @property
    def consented(self) -> bool:
        return (self.consent_admin.value or 0) > 0 or (
            (self.consent_user.value or 0) > 0 or self.consent_user.suppressed_below is not None
        )


@dataclass(frozen=True, slots=True)
class AiAppObservationRead:
    status: ReadStatus = "ok"
    observations: tuple[AiAppObservation, ...] = ()
    truncated: bool = False
    reason: str | None = None
    #: Reports that looked like shadow-AI reports but did not decode (skipped, counted).
    skipped_invalid: int = 0


@runtime_checkable
class AiAppObservationReader(Protocol):
    async def read(self) -> AiAppObservationRead: ...


class UsageLister(Protocol):
    async def list(
        self,
        customer_id: str,
        *,
        limit: int = 200,
        report_id_prefix: str | None = None,
        period_from: datetime | None = None,
    ) -> Sequence[UsageReport]: ...


def _count(report: UsageReport, metric: str, app_id: str) -> Count:
    for m in report.metrics:
        if m.metric != metric or app_id_of(m.feature) != app_id:
            continue
        value = None if m.value is None else int(m.value)
        return Count(value, m.suppressed_below)
    return Count()


def decode_report(report: UsageReport) -> AiAppObservation | None:
    """The observation a shadow-AI report encodes, or None for any other report."""
    parsed = parse_report_id(report.report_id.root)
    if parsed is None or report.source_system != SOURCE_SYSTEM:
        return None
    app_ids = {app_id_of(m.feature) for m in report.metrics} - {None}
    if len(app_ids) != 1:
        return None
    app_id = min(a for a in app_ids if a is not None)
    key, day = parsed
    return AiAppObservation(
        app_key=key,
        app_id=app_id,
        day=day,
        users=_count(report, METRIC_USERS, app_id),
        sign_ins=_count(report, METRIC_SIGN_INS, app_id),
        consent_admin=_count(report, METRIC_CONSENT_ADMIN, app_id),
        consent_user=_count(report, METRIC_CONSENT_USER, app_id),
    )


class UsageReportObservationReader:
    """Shadow-AI observations of one customer and cloud from the last ``window_days`` days."""

    def __init__(
        self,
        repository: UsageLister,
        *,
        customer_id: str,
        cloud: str,
        window_days: int = 30,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repo = repository
        self._customer = customer_id
        self._cloud = cloud
        self._window = window_days
        self._clock = clock

    async def read(self) -> AiAppObservationRead:
        oldest = (self._clock() - timedelta(days=self._window)).astimezone(UTC).date()
        try:
            # Only shadow-AI reports of the window, so other connectors never fill the page.
            reports = list(
                await self._repo.list(
                    self._customer,
                    limit=MAX_REPORTS,
                    report_id_prefix=REPORT_PREFIX,
                    period_from=datetime.combine(oldest, time.min, tzinfo=UTC),
                )
            )
        except Exception as exc:
            logger.warning(
                "shadow-ai usage read failed",
                extra={"event": "worker.shadow_ai_usage_unreadable", "error": type(exc).__name__},
            )
            return AiAppObservationRead(status="unreadable", reason="usage_read_failed")
        found: list[AiAppObservation] = []
        skipped = 0
        for report in reports:
            if parse_report_id(report.report_id.root) is None:
                continue
            if report.cloud.root != self._cloud:
                continue  # another cloud's data is never read across (no bridging)
            obs = decode_report(report)
            if obs is None:
                skipped += 1
                continue
            if obs.day >= oldest:
                found.append(obs)
        return AiAppObservationRead(
            observations=tuple(found),
            truncated=len(reports) >= MAX_REPORTS,
            skipped_invalid=skipped,
        )
