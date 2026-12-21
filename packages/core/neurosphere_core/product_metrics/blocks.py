"""Measurement blocks for the product success metrics (PRP-134 items 3 and 5).

A block is a measurement, not a verdict: it carries a numerator, a denominator, the window, the
source and a printed "how measured" text, plus the original PRD figure labelled as a target. It
has no pass or fail flag and no wording that grades the number.

Statuses: ``measured``; ``insufficient_data`` (a group is smaller than ``min_group``, so the
count and the ratio are withheld); ``unavailable`` (with a reason code); ``not_measurable``
(the comparison needs data that does not exist).

Suppression rule: a number that counts people is withheld when the group is smaller than
``min_group``. Only COMPLETE ISO weeks are reported, so two reads of the same week cannot be
subtracted to see one person arrive.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict

from neurosphere_core.product_metrics.digest import week_bounds
from neurosphere_core.product_metrics.store import TurnStats

__all__ = [
    "ACCEPTANCE_KEY",
    "ANSWER_TIME_KEY",
    "COMPLETENESS_KEY",
    "WAU_KEY",
    "BlockStatus",
    "Comparison",
    "MeasurementBlock",
    "WeekPoint",
    "acceptance_block",
    "answer_time_block",
    "suppressed",
    "weekly_active_block",
]

BlockStatus = Literal["measured", "insufficient_data", "unavailable", "not_measurable"]
DataOrigin = Literal["synthetic", "real"]

ACCEPTANCE_KEY: Final = "recommendation_acceptance"
COMPLETENESS_KEY: Final = "agent_metadata_completeness"
WAU_KEY: Final = "copilot_weekly_active_users"
ANSWER_TIME_KEY: Final = "copilot_answer_time"

TARGETS: Final = {
    ACCEPTANCE_KEY: "Target (original PRD): more than 60 percent",
    WAU_KEY: "Target (original PRD): more than 40 percent",
    COMPLETENESS_KEY: "Target (original PRD): more than 95 percent",
    ANSWER_TIME_KEY: "Target (original PRD): 80 percent less time than manual search",
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WeekPoint(_Model):
    """One complete ISO week. Counts of people or small turn groups are ``None`` when suppressed."""

    week: str
    window_start: datetime
    window_end: datetime
    active_users: int | None = None
    sample_count: int | None = None
    median_ms: int | None = None
    p95_ms: int | None = None
    outcomes: dict[str, int] | None = None
    suppressed: bool = False


class Comparison(_Model):
    status: BlockStatus
    reason: str
    text: str


class MeasurementBlock(_Model):
    key: str
    label: str
    status: BlockStatus
    reason: str | None = None
    numerator: int | None = None
    denominator: int | None = None
    value: float | None = None
    window_start: datetime | None = None
    window_end: datetime | None = None
    source: str
    basis: str
    target: str
    data_origin: DataOrigin
    weeks: list[WeekPoint] = []
    comparison: Comparison | None = None


def suppressed(count: int, group: int) -> bool:
    """True when a count of people (or of a small group) must be withheld."""
    return count < group


def acceptance_block(
    *,
    accepts: int,
    rejects: int,
    window_start: datetime,
    window_end: datetime,
    data_origin: DataOrigin,
) -> MeasurementBlock:
    """Reads the matcher's counts; the rate is ``accepts / (accepts + rejects)``, null at 0."""
    denominator = accepts + rejects
    return MeasurementBlock(
        key=ACCEPTANCE_KEY,
        label="Recommendation acceptance rate",
        status="measured",
        numerator=accepts,
        denominator=denominator,
        value=accepts / denominator if denominator else None,
        window_start=window_start,
        window_end=window_end,
        source="recommendations.match_metrics",
        basis=(
            "Accepted recommendations divided by accepted plus rejected ones in this domain "
            "and window, as the agent matcher counts them. Recommendations nobody answered are "
            "not in the denominator. No answers gives no value, not zero."
        ),
        target=TARGETS[ACCEPTANCE_KEY],
        data_origin=data_origin,
    )


def weekly_active_block(
    *,
    weeks: list[tuple[str, int]],
    principals: int | None,
    group: int,
    data_origin: DataOrigin,
    principals_label: str = "principals with a role in the customer's policy store",
) -> MeasurementBlock:
    """``weeks`` is ``[(iso_week, distinct_active_users)]``, newest first, complete weeks only."""
    points: list[WeekPoint] = []
    for week, users in weeks:
        start, end = week_bounds(week)
        hidden = suppressed(users, group)
        points.append(
            WeekPoint(
                week=week,
                window_start=start,
                window_end=end,
                active_users=None if hidden else users,
                suppressed=hidden,
            )
        )
    basis = (
        "Distinct people who started at least one copilot turn in the last complete ISO week, "
        f"divided by the {principals_label}, counted when you read this page "
        "(as at read time; the count changes as people are added or removed). People are "
        "counted from a week-bound digest, never by name, and nothing here lists or ranks them. "
        f"A week with fewer than {group} active people is withheld."
    )
    base = {
        "key": WAU_KEY,
        "label": "Copilot weekly active users",
        "source": "product_usage",
        "basis": basis,
        "target": TARGETS[WAU_KEY],
        "data_origin": data_origin,
        "weeks": points,
    }
    if not points:
        return MeasurementBlock(status="unavailable", reason="no_complete_week", **base)
    latest = points[0]
    start, end = latest.window_start, latest.window_end
    if latest.suppressed:
        return MeasurementBlock(
            status="insufficient_data",
            reason="group_below_minimum",
            window_start=start,
            window_end=end,
            **base,
        )
    if principals is None:
        return MeasurementBlock(
            status="unavailable",
            reason="policy_store_unavailable",
            window_start=start,
            window_end=end,
            **base,
        )
    assert latest.active_users is not None
    return MeasurementBlock(
        status="measured",
        numerator=latest.active_users,
        denominator=principals,
        value=latest.active_users / principals if principals else None,
        window_start=start,
        window_end=end,
        **base,
    )


def answer_time_block(
    *, weeks: list[tuple[str, TurnStats]], group: int, data_origin: DataOrigin
) -> MeasurementBlock:
    """Latency of the copilot per complete week: median and p95 from request to terminal event."""
    points: list[WeekPoint] = []
    for week, stats in weeks:
        start, end = week_bounds(week)
        hidden = suppressed(stats.sample_count, group)
        outcomes: dict[str, int] | None = None
        if not hidden:
            # An outcome bucket below the group size is folded into "other" so a bucket of one
            # cannot be read off by subtracting the others from the total.
            outcomes = {k: v for k, v in stats.outcomes.items() if v >= group}
            rest = stats.sample_count - sum(outcomes.values())
            if rest:
                outcomes["other"] = rest
        points.append(
            WeekPoint(
                week=week,
                window_start=start,
                window_end=end,
                sample_count=None if hidden else stats.sample_count,
                median_ms=None if hidden else stats.median_ms,
                p95_ms=None if hidden else stats.p95_ms,
                outcomes=outcomes,
                suppressed=hidden,
            )
        )
    comparison = Comparison(
        status="not_measurable",
        reason="no_baseline",
        text=(
            "The original PRD target compares the copilot with manual search. No manual-search "
            "time was ever measured, so the comparison is not measured here; this block reports "
            "the copilot's own answer time only."
        ),
    )
    basis = (
        "Time from the copilot accepting a question to its final event (answer, abstention, "
        "refusal or error), per complete ISO week, as median and 95th percentile, with the "
        f"sample count and the outcome mix. A week with fewer than {group} turns is withheld; "
        "outcome groups below that size are folded into other. No question text is recorded."
    )
    base = {
        "key": ANSWER_TIME_KEY,
        "label": "Copilot answer time",
        "source": "product_usage",
        "basis": basis,
        "target": TARGETS[ANSWER_TIME_KEY],
        "data_origin": data_origin,
        "weeks": points,
        "comparison": comparison,
    }
    if not points:
        return MeasurementBlock(status="unavailable", reason="no_complete_week", **base)
    latest = points[0]
    return MeasurementBlock(
        status="insufficient_data" if latest.suppressed else "measured",
        reason="group_below_minimum" if latest.suppressed else None,
        window_start=latest.window_start,
        window_end=latest.window_end,
        **base,
    )
