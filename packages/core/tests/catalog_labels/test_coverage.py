"""Coverage states: nothing reads as complete when labels are off, stale or unsupported."""

from __future__ import annotations

from neurosphere_core.catalog.labels import SystemConnection, build_coverage, effective_sensitivity

from .labels_support import connection, labelled, mapping

LABEL = ("purview", "classification", "x")


def _cov(assets, conns, cloud="commercial"):  # type: ignore[no-untyped-def]
    values = [
        effective_sensitivity(a, [mapping([("classification", "x", ["pii"], None)])])
        for a in assets
    ]
    return build_coverage(assets, values, conns, cloud)


def _purview(cov):  # type: ignore[no-untyped-def]
    return next(s for s in cov.systems if s.system == "purview")


def test_not_connected_without_a_config() -> None:
    cov = _cov([labelled("a")], [])
    assert _purview(cov).state == "not_connected"
    assert cov.state == "not_connected"
    assert _purview(cov).end_of_support == "2027-11-12"
    assert "retiring" in _purview(cov).limitations


def test_connected_after_a_healthy_run_with_counts() -> None:
    cov = _cov([labelled("a", [LABEL]), labelled("b")], [connection()])
    row = _purview(cov)
    assert (row.state, row.assets_matched, row.assets_in_scope) == ("connected", 1, 2)


def test_partial_when_failing_or_stale() -> None:
    for state in ("degraded", "failing", "rate_limited", "stale"):
        assert _purview(_cov([labelled("a")], [connection(run_state=state)])).state == "partial"


def test_never_succeeded_is_not_connected() -> None:
    conn = SystemConnection("purview", configured=True, run_state="healthy", last_success=None)
    assert _purview(_cov([labelled("a")], [conn])).state == "not_connected"


def test_government_purview_labels_are_not_supported() -> None:
    row = _purview(_cov([labelled("a")], [connection()], cloud="government"))
    assert row.state == "not_connected"
    assert row.reason == "labels_not_supported_in_government"


def test_government_unity_catalog_is_not_supported() -> None:
    # PRP-121: Government Databricks regions have no Unity Catalog (issue 592).
    conn = SystemConnection(
        "unity_catalog",
        configured=True,
        run_state="healthy",
        last_success=connection().last_success,
    )
    cov = _cov([labelled("a")], [conn], cloud="government")
    row = next(s for s in cov.systems if s.system == "unity_catalog")
    assert (row.state, row.reason) == (
        "not_connected",
        "unity_catalog_not_supported_in_government",
    )


def test_unmapped_labels_are_counted_per_system() -> None:
    asset = labelled("a", [("purview", "tag", "zzz")])
    assert _purview(_cov([asset], [connection()])).unmapped_labels == 1
