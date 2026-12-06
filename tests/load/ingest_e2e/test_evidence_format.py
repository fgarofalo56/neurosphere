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
