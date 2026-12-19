"""Worker side of the over-privilege rules (PRP-119): the catalog reader and the rule builder."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence

from neurosphere_core.aggregates.subject import SubjectMetricsReader
from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.detections import DetectionRule
from neurosphere_core.detections.over_privilege import (
    ExcessWriteEntitlementRule,
    UnusedEntitlementRule,
)
from neurosphere_core.scope import IdentityScope

from neurosphere_workers.detections.over_privilege.readers import CatalogEntitlementReader

__all__ = ["CatalogEntitlementReader", "build_over_privilege_rules"]


def build_over_privilege_rules(
    repository: CatalogRepository,
    scope_provider: Callable[[], Awaitable[IdentityScope]],
    domain_ids: Sequence[str],
    *,
    metrics: SubjectMetricsReader | None,
    customer_id: str,
    window_days: int,
    max_identities: int,
) -> list[DetectionRule]:
    """The two rules over one catalog reader (the rules ask for the same window)."""
    reader = CatalogEntitlementReader(
        repository,
        scope_provider,
        domain_ids,
        metrics=metrics,
        customer_id=customer_id,
        max_identities=max_identities,
    )
    return [
        UnusedEntitlementRule(reader, window_days=window_days),
        ExcessWriteEntitlementRule(reader, window_days=window_days),
    ]
