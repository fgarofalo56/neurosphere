"""Activity evidence for "never used" claims (PRP-119, owner decision GD-34).

A subject has activity evidence when the aggregates hold at least one subject point with events
inside the evidence window. Without it nothing may be said about non-use: the caller counts the
subject under ``no_activity_evidence`` and produces no finding. The hour grain is retained for
``HOUR_RETENTION_DAYS``, so the evidence window is the claim window capped at that retention; it
shows the subject was active recently, not for every day of a longer window.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Final

from neurosphere_core.aggregates.models import HOUR_RETENTION_DAYS, AggregateWindow
from neurosphere_core.aggregates.subject import (
    SubjectKind,
    SubjectMetricsReader,
    subject_series_key,
)
from neurosphere_core.catalog.protocol import CatalogEntity

__all__ = ["has_activity", "metric_key"]

_METRIC_KINDS: Final[dict[str, SubjectKind]] = {
    "agent": "agent",
    "agent_version": "agent",
    "tool": "tool",
    "service": "service",
}


def _text(value: object) -> str | None:
    while hasattr(value, "root"):
        value = getattr(value, "root")  # noqa: B009 - ``value`` is typed ``object``
    return None if value is None else str(value)


def metric_key(subject: CatalogEntity) -> tuple[SubjectKind, str] | None:
    """The subject-series kind and key of ``subject``; an agent version uses its agent's series.

    ``None`` for subjects with no subject series (MCP servers), which can never show activity.
    """
    kind = _METRIC_KINDS.get(subject.entity_type)
    if kind is None:
        return None
    owner = _text(getattr(subject, "agent_id", None)) or subject.id
    return kind, subject_series_key(kind, owner)


async def has_activity(
    metrics: SubjectMetricsReader | None,
    customer_id: str,
    subject: CatalogEntity,
    now: datetime,
    window_days: int,
) -> bool:
    """True only when a subject point with events exists in the (retention-capped) window."""
    keyed = metric_key(subject)
    domain = _text(getattr(subject, "domain_id", None))
    if keyed is None or metrics is None or domain is None:
        return False
    days = max(1, min(window_days, HOUR_RETENTION_DAYS))
    window = AggregateWindow(start=now - timedelta(days=days), end=now)
    try:
        lookup = await metrics.latest_subject_points(
            customer_id, domain, keyed[0], [keyed[1]], window
        )
    except Exception:
        return False  # unreadable evidence is no evidence
    return any(point.event_count > 0 for point in lookup.points.values())
