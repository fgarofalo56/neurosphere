"""PRP-131 item 1: a record derived from an evaluation result copies pointers, not scores."""

from __future__ import annotations

import json

import pytest
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.evaluation.safety import (
    NO_SAFETY_DIMENSION,
    record_from_evaluation_result,
)

from .safety_world import NOW, VERSION_A, evaluation_result, principal_id


def test_the_record_points_at_the_evaluation_and_its_dataset() -> None:
    result = evaluation_result()
    record = record_from_evaluation_result(result, principal_id("b"), NOW)
    assert record.origin == "internal" and record.method == "content_safety_eval"
    assert record.subject_id == VERSION_A
    assert record.dataset is not None
    assert record.dataset.dataset_id.root == result.dataset.dataset_id.root
    assert record.dataset.dataset_version.root == result.dataset.dataset_version.root
    refs = [r.root if hasattr(r, "root") else r for r in record.evidence_refs]
    assert f"evaluation:{result.evaluation_id.root}" in refs
    assert record.performed_at.root == result.completed_at.root
    assert record.recorded_by.root == principal_id("b")


def test_no_score_is_copied() -> None:
    result = evaluation_result()
    record = record_from_evaluation_result(result, principal_id("b"), NOW)
    body = json.dumps(record.model_dump(mode="json"))
    assert "0.82" not in body and "uncertainty" not in body and "scale" not in body
    counts = record.findings_by_severity.model_dump(mode="json")
    assert set(counts.values()) == {None}
    assert record.passed is None


def test_the_id_is_deterministic_per_evaluation_and_principal() -> None:
    result = evaluation_result()
    a = record_from_evaluation_result(result, principal_id("b"), NOW)
    b = record_from_evaluation_result(result, principal_id("b"), NOW)
    c = record_from_evaluation_result(result, principal_id("c"), NOW)
    assert a.record_id.root == b.record_id.root != c.record_id.root


def test_a_result_without_a_safety_dimension_is_refused() -> None:
    result = evaluation_result()
    raw = result.model_dump(mode="json")
    raw["scores"] = [s for s in raw["scores"] if s["dimension"] != "safety"]
    other = type(result).model_validate(raw)
    with pytest.raises(InvalidSchemaError) as raised:
        record_from_evaluation_result(other, principal_id("b"), NOW)
    assert raised.value.reason == NO_SAFETY_DIMENSION
