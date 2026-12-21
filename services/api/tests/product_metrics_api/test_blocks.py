"""Mapping of the catalog completeness response into a block (PRP-134 item 5)."""

from __future__ import annotations

from neurosphere_api.catalog.undeclared.models import (
    CompletenessMetric,
    CompletenessMetrics,
    CompletenessResponse,
)
from neurosphere_api.metrics.product.service import _completeness  # pyright: ignore[reportPrivateUsage]


def _metric(
    count: int | None, *, status: str = "available", reason: str | None = None
) -> CompletenessMetric:
    return CompletenessMetric(
        status=status,  # type: ignore[arg-type]
        count=count,
        ratio=None,
        basis=f"basis for {count}",
        reason=reason,
    )


def _response(
    all_three: CompletenessMetric, *, total: int = 10, truncated: bool = False
) -> CompletenessResponse:
    return CompletenessResponse(
        total=total,
        metrics=CompletenessMetrics(
            owner=_metric(9),
            version_label=_metric(8),
            capability_tags=_metric(None, status="unavailable", reason="field_missing"),
            all_three=all_three,
        ),
        ratio=None,
        truncated=truncated,
        scanned=total,
        max_scan_pages=5,
    )


def test_measured_block_uses_the_catalog_counts_without_recomputing() -> None:
    block = _completeness(_response(_metric(7)), "real")
    assert block.status == "measured"
    assert (block.numerator, block.denominator, block.value) == (7, 10, 0.7)
    owner, version, tags = block.parts
    assert (owner.numerator, owner.denominator) == (9, 10)
    assert (version.numerator, version.denominator) == (8, 10)
    assert tags.status == "unavailable" and tags.reason == "field_missing"
    assert tags.numerator is None  # unavailable stays unavailable, never zero


def test_an_unavailable_overall_metric_makes_the_block_unavailable() -> None:
    block = _completeness(
        _response(_metric(None, status="unavailable", reason="no_semver")), "real"
    )
    assert block.status == "unavailable" and block.reason == "no_semver"
    assert block.numerator is None and block.value is None


def test_no_agents_gives_no_ratio() -> None:
    block = _completeness(_response(_metric(0), total=0), "real")
    assert block.status == "measured" and block.numerator == 0 and block.denominator == 0
    assert block.value is None


def test_a_truncated_scan_is_marked_partial() -> None:
    block = _completeness(_response(_metric(3), truncated=True), "real")
    assert block.partial is True and "partial" in block.basis
