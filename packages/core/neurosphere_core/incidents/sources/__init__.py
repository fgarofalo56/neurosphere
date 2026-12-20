"""Signal sources (PRP-132 item 2): one small adapter per source behind ``SignalSource``."""

from neurosphere_core.incidents.sources.base import (
    MAX_SIGNALS_PER_RULE,
    OUT_OF_SCOPE,
    SOURCE_NOT_WIRED,
    SOURCE_UNAVAILABLE,
    SignalSource,
    SourceRead,
    canonical_in_rule,
    make_signal,
)
from neurosphere_core.incidents.sources.budgets import (
    BudgetSource,
    BudgetStatusReader,
    budget_canonical_id,
)
from neurosphere_core.incidents.sources.controls import (
    ControlSource,
    ControlSummaryReader,
    control_canonical_id,
)
from neurosphere_core.incidents.sources.recommendations import (
    CosmosRecommendationRows,
    InMemoryRecommendationRows,
    RecommendationRows,
    RecommendationSource,
)
from neurosphere_core.incidents.sources.violations import ViolationSource

__all__ = [
    "MAX_SIGNALS_PER_RULE",
    "OUT_OF_SCOPE",
    "SOURCE_NOT_WIRED",
    "SOURCE_UNAVAILABLE",
    "BudgetSource",
    "BudgetStatusReader",
    "ControlSource",
    "ControlSummaryReader",
    "CosmosRecommendationRows",
    "InMemoryRecommendationRows",
    "RecommendationRows",
    "RecommendationSource",
    "SignalSource",
    "SourceRead",
    "ViolationSource",
    "budget_canonical_id",
    "canonical_in_rule",
    "control_canonical_id",
    "make_signal",
]
