"""Schema validation of ``ingest-e2e/v1`` evidence (offline)."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from .evidence import (
    EXCLUSIONS,
    SCHEMA_VERSION,
    build_evidence,
    validate_document,
    write_evidence,
)
from .probe import POINT_CATALOG, POINT_MAP, ProbeSample

T0 = datetime(2026, 12, 6, 10, 0, 0, tzinfo=UTC)


def _sample(i: int, catalog: float | None, map_: float | None, status: int = 202) -> ProbeSample:
    return ProbeSample(f"p{i}", f"ext-{i}", f"agent-{i}", status, None, catalog, map_)


def _doc(**overrides: Any) -> dict[str, Any]:
    samples = [_sample(i, 1.0 + i, 2.0 + i) for i in range(5)] + [_sample(5, None, None)]
    samples.append(_sample(6, None, None, status=429))
    return build_evidence(
        samples,
        environment_label="unit-test",
        rate_per_second=0.5,
        timeout_seconds=30.0,
        started_at=T0,
        finished_at=T0,
        sha="a" * 40,
        **overrides,
    )


def test_produced_document_validates_and_carries_the_required_content() -> None:
    doc = _doc()
    validate_document(doc)
    assert doc["schema_version"] == SCHEMA_VERSION == "ingest-e2e/v1"
    assert doc["definition"] and doc["percentile_method"].startswith("nearest-rank")
    assert doc["exclusions"] == list(EXCLUSIONS)
    assert any("browser rendering" in e for e in doc["exclusions"])
    assert doc["target"]["p95_seconds_at_most"] == 5.0
    assert doc["target"]["asserted"] is False
    assert "p95 < 5s" in doc["target"]["quoted_from"]
    assert "Planning targets" in doc["target"]["planning_targets_quoted"]
    assert doc["environment_label"] == "unit-test" and doc["git_sha"] == "a" * 40
    assert doc["probe"]["probes_sent"] == 7 and doc["probe"]["post_failures"] == 1
    assert doc["probe"]["agents_removed"] == 0


def test_points_report_percentiles_counts_and_meets_target_as_data() -> None:
    points = _doc()["observation_points"]
    catalog = points[POINT_CATALOG]
    assert (catalog["samples"], catalog["never_arrived"]) == (5, 1)
    assert catalog["p50_seconds"] == 3.0 and catalog["max_seconds"] == 5.0
    # one lost probe out of six: nearest-rank p95 is rank 6 = lost, so the target is not met
    assert catalog["meets_target"] is False
    assert set(points) == {POINT_CATALOG, POINT_MAP}


def test_extra_sections_are_allowed_for_later_items() -> None:
    doc = _doc(extensions={"throughput": {"achieved_events_per_second": 120.0}})
    doc["profile"] = {"name": "pilot-1k"}  # item 5 adds top-level sections without a schema break
    validate_document(doc)


def test_document_round_trips_through_the_writer(tmp_path: Path) -> None:
    path = write_evidence(tmp_path / "out", _doc())
    assert path.name == "ingest-e2e-2026-12-06.json"
    validate_document(json.loads(path.read_text(encoding="utf-8")))


def _mutations() -> list[tuple[str, Any]]:
    def drop(key: str) -> Any:
        def apply(doc: dict[str, Any]) -> None:
            del doc[key]

        return apply

    def wrong_version(doc: dict[str, Any]) -> None:
        doc["schema_version"] = "ingest-e2e/v2"

    def missing_point(doc: dict[str, Any]) -> None:
        del doc["observation_points"][POINT_MAP]

    def unordered_percentiles(doc: dict[str, Any]) -> None:
        doc["observation_points"][POINT_MAP]["p95_seconds"] = 99.0

    def negative_latency(doc: dict[str, Any]) -> None:
        doc["observation_points"][POINT_CATALOG]["p50_seconds"] = -1.0

    def counts_do_not_add_up(doc: dict[str, Any]) -> None:
        doc["observation_points"][POINT_CATALOG]["never_arrived"] += 3

    def empty_exclusions(doc: dict[str, Any]) -> None:
        doc["exclusions"] = []

    def asserted_target(doc: dict[str, Any]) -> None:
        doc["target"]["asserted"] = True

    def unknown_point_field(doc: dict[str, Any]) -> None:
        doc["observation_points"][POINT_MAP]["p77_seconds"] = 1.0

    return [
        ("no schema_version", drop("schema_version")),
        ("no definition", drop("definition")),
        ("no target", drop("target")),
        ("wrong version", wrong_version),
        ("missing observation point", missing_point),
        ("percentiles out of order", unordered_percentiles),
        ("negative latency", negative_latency),
        ("counts mismatch", counts_do_not_add_up),
        ("empty exclusions", empty_exclusions),
        ("target asserted", asserted_target),
        ("unknown field inside a point", unknown_point_field),
    ]


@pytest.mark.parametrize(("label", "mutate"), _mutations(), ids=[m[0] for m in _mutations()])
def test_malformed_documents_are_rejected(label: str, mutate: Any) -> None:
    doc = copy.deepcopy(_doc())
    mutate(doc)
    with pytest.raises(ValidationError):
        validate_document(doc)


def test_writer_refuses_an_invalid_document(tmp_path: Path) -> None:
    doc = _doc()
    doc["schema_version"] = "nope"
    with pytest.raises(ValidationError):
        write_evidence(tmp_path, doc)
    assert not list(tmp_path.glob("*.json"))


# -- item 5 additions: optional sections, v1 stays valid -----------------------------------------


def test_item_four_documents_stay_valid_without_the_new_sections() -> None:
    parsed = validate_document(_doc())
    assert parsed.throughput is None and parsed.scaling is None and parsed.notes == []


def test_delta_node_cap_note_cites_the_real_constant() -> None:
    from neurosphere_api.realtime.source import MAX_DELTA_SUBJECT_NODES

    from .evidence import DELTA_NODE_CAP_NOTE, MAX_DELTA_SUBJECT_NODES_CITED

    assert MAX_DELTA_SUBJECT_NODES_CITED == MAX_DELTA_SUBJECT_NODES
    assert "MAX_DELTA_SUBJECT_NODES" in DELTA_NODE_CAP_NOTE and "under-count" in DELTA_NODE_CAP_NOTE


def test_a_not_sampled_series_needs_a_reason_and_no_values() -> None:
    from .evidence import SeriesDoc

    SeriesDoc(status="not_sampled", reason="no command supplied")
    with pytest.raises(ValidationError):
        SeriesDoc(status="not_sampled")
    with pytest.raises(ValidationError):
        SeriesDoc(status="not_sampled", reason="r", samples=[{"offset_seconds": 0, "edge": 1}])


def test_a_dead_probe_feed_is_a_field_of_its_own() -> None:
    doc = _doc(sections={"probe_feed": {"connected": False, "failure": "ModuleNotFoundError"}})
    assert doc["probe_feed"]["failure"] == "ModuleNotFoundError"
    assert doc["observation_points"][POINT_MAP]["never_arrived"] >= 1


def test_targets_table_marks_the_10k_bar_inapplicable_to_a_pilot_run() -> None:
    from .evidence import targets_table

    points = _doc()["observation_points"]
    rows = targets_table(
        target_events_per_second=1000.0,
        achieved_events_per_second=120.0,
        observation_points=points,
    )
    by_metric = {r["metric"]: r for r in rows}
    assert by_metric["achieved_events_per_second"]["meets_target"] is False
    assert by_metric[f"e2e_p95_seconds:{POINT_MAP}"]["applicable_to_this_run"] is False
    assert by_metric[f"e2e_p95_seconds:{POINT_MAP}"]["target_value"] == 5.0
    big = targets_table(
        target_events_per_second=10_000.0,
        achieved_events_per_second=None,
        observation_points=points,
    )
    assert big[0]["meets_target"] is None and big[1]["applicable_to_this_run"] is True


COMMITTED_INGEST_EVIDENCE = (
    Path(__file__).resolve().parents[3] / "docs" / "evidence" / "G07" / "ingest"
)


def test_committed_ingest_evidence_validates() -> None:
    files = sorted(COMMITTED_INGEST_EVIDENCE.glob("*.json"))
    if not files:
        pytest.skip("no committed docs/evidence/G07/ingest/*.json yet")
    for path in files:
        validate_document(json.loads(path.read_text(encoding="utf-8")))
