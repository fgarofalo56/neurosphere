"""Compute the product metrics blocks (PRP-134 item 5).

Nothing here checks permissions: the route dependencies did, before any of this ran. A missing or
failing upstream degrades its own block to ``unavailable`` with a reason code and never fails the
response (issue 560: an answer that says "cannot measure" is a 200, not a 503).

The domain route reads two things the platform already measures: the agent matcher's acceptance
counts and the catalog completeness numbers. It recomputes neither. The customer route reads the
usage store: distinct active people per complete ISO week and the answer time of the copilot.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Final

from fastapi import Request
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.product_metrics import (
    ACCEPTANCE_KEY,
    ANSWER_TIME_KEY,
    COMPLETENESS_KEY,
    WAU_KEY,
    Comparison,
    DataOrigin,
    MeasurementBlock,
    PartPoint,
    TurnStats,
    UsageStore,
    acceptance_block,
    answer_time_block,
    completeness_block,
    full_weeks_before,
    min_group,
    unavailable_block,
    weekly_active_block,
)
from neurosphere_core.scope import IdentityScope

from neurosphere_api.catalog.undeclared.models import CompletenessMetric, CompletenessResponse
from neurosphere_api.catalog.undeclared.service import UndeclaredService
from neurosphere_api.copilot.dependencies import read_copilot_status
from neurosphere_api.metrics.product.dependencies import ProductMetricsPlane

__all__ = ["WEEKS_SHOWN", "customer_blocks", "domain_blocks"]

WEEKS_SHOWN: Final = 4
_NO_BASELINE: Final = Comparison(
    status="not_measurable",
    reason="no_baseline",
    text=(
        "The original PRD target compares the copilot with manual search. No manual-search time "
        "was ever measured, so the comparison is not measured here."
    ),
)


def _part(label: str, metric: CompletenessMetric, total: int) -> PartPoint:
    if metric.status != "available" or metric.count is None:
        return PartPoint(
            label=label,
            status="unavailable",
            reason=metric.reason or "field_unavailable",
            basis=metric.basis,
        )
    return PartPoint(
        label=label,
        status="measured",
        numerator=metric.count,
        denominator=total,
        basis=metric.basis,
    )


def _completeness(response: CompletenessResponse, origin: DataOrigin) -> MeasurementBlock:
    metrics = response.metrics
    total = response.total
    parts = [
        _part("Owner", metrics.owner, total),
        _part("Version label", metrics.version_label, total),
        _part("Capability tags", metrics.capability_tags, total),
    ]
    return completeness_block(
        total=total,
        all_three=_part("Owner, version label and capability tags", metrics.all_three, total),
        parts=parts,
        truncated=response.truncated,
        data_origin=origin,
    )


async def _acceptance_block(
    request: Request,
    scope: IdentityScope,
    domain: str,
    since: datetime,
    until: datetime,
    origin: DataOrigin,
) -> MeasurementBlock:
    state = request.app.state
    matcher: Any = getattr(state, "agent_matcher", None)
    if matcher is None or not hasattr(matcher, "metrics"):
        reason = getattr(state, "agent_matcher_unavailable", None)
        return unavailable_block(
            ACCEPTANCE_KEY,
            reason if isinstance(reason, str) and reason else "matcher_disabled",
            origin,
        )
    try:
        stats = await matcher.metrics(scope, domain, since, until)
    except Exception:
        return unavailable_block(ACCEPTANCE_KEY, "matcher_unavailable", origin)
    return acceptance_block(
        accepts=stats.accepts,
        rejects=stats.rejects,
        window_start=since,
        window_end=until,
        data_origin=origin,
    )


async def _completeness_block(
    request: Request, scope: IdentityScope, now: datetime, origin: DataOrigin
) -> MeasurementBlock:
    repository = getattr(request.app.state, "catalog_repository", None)
    if not isinstance(repository, CatalogRepository):
        return unavailable_block(COMPLETENESS_KEY, "catalog_unavailable", origin)
    try:
        response = await UndeclaredService(repository, lambda: now).completeness(scope)
    except Exception:
        return unavailable_block(COMPLETENESS_KEY, "catalog_unavailable", origin)
    return _completeness(response, origin)


async def domain_blocks(
    request: Request,
    scope: IdentityScope,
    domain: str,
    plane: ProductMetricsPlane,
    now: datetime,
    *,
    days: int,
) -> list[MeasurementBlock]:
    """Acceptance (this domain) and completeness (the domains the caller can read)."""
    return [
        await _acceptance_block(
            request, scope, domain, now - timedelta(days=days), now, plane.data_origin
        ),
        await _completeness_block(request, scope, now, plane.data_origin),
    ]


async def _principal_count(request: Request, customer_id: str) -> int | None:
    """Principals holding any role, counted now. ``None`` when it cannot be counted exactly."""
    from neurosphere_core.auth.scope.policy_admin import MAX_LIST_LIMIT

    identity: Any = getattr(request.app.state, "identity_admin", None)
    admin: Any = getattr(identity, "policy_admin", None)
    lister = getattr(admin, "list_principals", None)
    if lister is None:
        return None
    try:
        docs = await lister(customer_id, limit=MAX_LIST_LIMIT)
    except Exception:
        return None
    if len(docs) >= MAX_LIST_LIMIT:
        return None  # the list hit its page bound: the count would be a lower bound
    return sum(1 for d in docs if d.role_assignments)


async def _usage(
    usage: UsageStore, customer_id: str, weeks: list[str]
) -> tuple[list[tuple[str, int]], list[tuple[str, TurnStats]]]:
    users: list[tuple[str, int]] = []
    stats: list[tuple[str, TurnStats]] = []
    for week in weeks:
        users.append((week, await usage.distinct_users(customer_id, week)))
        stats.append((week, await usage.turn_stats(customer_id, week)))
    return users, stats


def _both_unavailable(reason: str, origin: DataOrigin) -> list[MeasurementBlock]:
    return [
        unavailable_block(WAU_KEY, reason, origin),
        unavailable_block(ANSWER_TIME_KEY, reason, origin, comparison=_NO_BASELINE),
    ]


async def customer_blocks(
    request: Request, scope: IdentityScope, plane: ProductMetricsPlane, now: datetime
) -> list[MeasurementBlock]:
    """Weekly active users and answer time of the copilot, for the caller's customer."""
    origin = plane.data_origin
    copilot = read_copilot_status(request)
    if copilot.state != "ready":
        return _both_unavailable(f"copilot_{copilot.state}", origin)
    if plane.usage is None:
        return _both_unavailable(plane.reason or "usage_disabled", origin)
    weeks = full_weeks_before(now, WEEKS_SHOWN)
    try:
        users, stats = await _usage(plane.usage, scope.customer_id, weeks)
    except Exception:
        return _both_unavailable("usage_store_unavailable", origin)
    group = min_group()
    principals = await _principal_count(request, scope.customer_id)
    return [
        weekly_active_block(weeks=users, principals=principals, group=group, data_origin=origin),
        answer_time_block(weeks=stats, group=group, data_origin=origin),
    ]
