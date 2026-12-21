"""Copilot usage records and product success-metric blocks (PRP-134).

Import the Cosmos store from ``neurosphere_core.product_metrics.cosmos_store`` (it pulls in the
Azure SDK).
"""

from neurosphere_core.product_metrics.blocks import (
    ACCEPTANCE_KEY,
    ANSWER_TIME_KEY,
    COMPLETENESS_KEY,
    WAU_KEY,
    Comparison,
    MeasurementBlock,
    WeekPoint,
    acceptance_block,
    answer_time_block,
    suppressed,
    weekly_active_block,
)
from neurosphere_core.product_metrics.digest import (
    full_weeks_before,
    iso_week,
    week_bounds,
    week_digest,
)
from neurosphere_core.product_metrics.settings import (
    digest_salt,
    min_group,
    ttl_days,
    usage_enabled,
)
from neurosphere_core.product_metrics.sink import (
    NoopUsageSink,
    StoreUsageSink,
    UsageSink,
    outcome_of,
)
from neurosphere_core.product_metrics.store import (
    InMemoryUsageStore,
    Outcome,
    TurnStats,
    UsageStore,
)

__all__ = [
    "ACCEPTANCE_KEY",
    "ANSWER_TIME_KEY",
    "COMPLETENESS_KEY",
    "WAU_KEY",
    "Comparison",
    "InMemoryUsageStore",
    "MeasurementBlock",
    "NoopUsageSink",
    "Outcome",
    "StoreUsageSink",
    "TurnStats",
    "UsageSink",
    "UsageStore",
    "WeekPoint",
    "acceptance_block",
    "answer_time_block",
    "digest_salt",
    "full_weeks_before",
    "iso_week",
    "min_group",
    "outcome_of",
    "suppressed",
    "ttl_days",
    "usage_enabled",
    "week_bounds",
    "week_digest",
    "weekly_active_block",
]
