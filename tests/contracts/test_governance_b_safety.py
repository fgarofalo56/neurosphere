"""Safety evaluation record contract (PRP-110 item 5).

``SafetyEvaluationRecord`` carries findings by severity and evidence by reference only. Unknown is
null, never 0. The PRP-56 claims scanner runs over the examples and descriptions. Nothing here
diffs against the v1 baseline snapshot.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from typing import Any

import pytest
from contract_support import (
    SCHEMA_ROOT,
    iter_subschemas,
    load_json,
    load_schema,
    model_for,
    schema_errors,
)
from neurosphere_core.compliance.claims import scan_for_claims
from pydantic import ValidationError
from test_governance_a_guards import governance_credential_findings, guard_name_findings

REL = "evaluation/v1/safety-evaluation-record.schema.json"
EXAMPLES = SCHEMA_ROOT / "evaluation" / "v1" / "examples"
NEW_EXAMPLE_FILES = sorted(EXAMPLES.glob("*/safety-evaluation-record.*.json"))
OPEN_ENDED = "open-ended: readers must tolerate unknown values"
SEVERITIES = ("critical", "high", "medium", "low", "info")


def _imported() -> dict[str, Any]:
    return copy.deepcopy(
        load_json(EXAMPLES / "valid" / "safety-evaluation-record.imported-red-team.json")
    )


def _internal() -> dict[str, Any]:
    return copy.deepcopy(
        load_json(EXAMPLES / "valid" / "safety-evaluation-record.internal-benchmark.json")
    )


def _errors(doc: Any) -> list[Any]:
    return list(schema_errors(REL, doc))


def _both_reject(doc: Any) -> None:
    assert _errors(doc)
    with pytest.raises(ValidationError):
        model_for(REL).model_validate(doc)


def _strings(node: Any) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def test_title_and_closed_objects() -> None:
    schema = load_schema(REL)
    assert schema["title"] == "SafetyEvaluationRecord"
    for sub in iter_subschemas(schema):
        if sub.node.get("type") == "object" or "properties" in sub.node:
            if sub.under_conditional or sub.pointer.startswith("/allOf/"):
                continue
            assert sub.node.get("additionalProperties") is False, sub.pointer
    for name, node in schema["$defs"].items():
        assert node.get("title"), name


@pytest.mark.parametrize("factory", [_imported, _internal])
def test_valid_examples_validate_in_both_models(factory: Any) -> None:
    doc = factory()
    assert not _errors(doc)
    model_for(REL).model_validate(doc)


def test_no_guard_name_or_credential_like_property() -> None:
    assert guard_name_findings(load_schema(REL)) == []
    assert governance_credential_findings(REL) == []


def test_no_free_text_field_exists() -> None:
    props = load_schema(REL)["properties"]
    for name in ("prompt", "attack_text", "output", "notes", "note", "findings_text", "text"):
        assert name not in props
        doc = _imported()
        doc[name] = "x"
        _both_reject(doc)
    # every string in the schema is bounded or an enum/pattern, and no property is open text
    for sub in iter_subschemas(load_schema(REL)):
        node = sub.node
        if node.get("type") == "string" and "enum" not in node and "$ref" not in node:
            assert "pattern" in node or "maxLength" in node, sub.pointer


def test_unknown_is_null_and_description_says_so() -> None:
    schema = load_schema(REL)
    assert "never 0" in schema["description"]
    counts = schema["$defs"]["findings_by_severity"]
    assert "never 0" in counts["description"]
    doc = _imported()
    doc["findings_by_severity"] = dict.fromkeys(SEVERITIES)
    doc["passed"] = None
    assert not _errors(doc)
    parsed = model_for(REL).model_validate(doc)
    assert parsed.passed is None  # type: ignore[attr-defined]
    for name in SEVERITIES:
        doc = _imported()
        del doc["findings_by_severity"][name]
        _both_reject(doc)


@pytest.mark.parametrize("severity", SEVERITIES)
@pytest.mark.parametrize("bad", [-1, 1.5, "3", True, 1_000_001])
def test_counts_reject_everything_but_non_negative_ints(severity: str, bad: Any) -> None:
    doc = _imported()
    doc["findings_by_severity"][severity] = bad
    assert _errors(doc)


def test_counts_accept_zero_and_null() -> None:
    doc = _imported()
    for severity in SEVERITIES:
        doc["findings_by_severity"][severity] = 0
    assert not _errors(doc)
    doc["findings_by_severity"]["info"] = None
    assert not _errors(doc)


def test_unknown_severity_key_rejected() -> None:
    doc = _imported()
    doc["findings_by_severity"]["catastrophic"] = 1
    _both_reject(doc)


@pytest.mark.parametrize(
    ("subject", "accepted"),
    [
        ("commercial:contoso:foundry:agent_version:support-bot/v3", True),
        ("commercial:contoso:foundry:model_deployment:gpt", True),
        ("commercial:contoso:foundry:agent:support-bot", False),
        ("commercial:contoso:foundry:tool:search", False),
        ("support-bot", False),
    ],
)
def test_subject_is_agent_version_or_model_deployment(subject: str, accepted: bool) -> None:
    doc = _imported()
    doc["subject_id"] = subject
    assert (not _errors(doc)) is accepted


def test_dataset_is_optional_with_default_null() -> None:
    doc = _imported()
    del doc["dataset"]
    assert not _errors(doc)
    assert model_for(REL).model_validate(doc).dataset is None  # type: ignore[attr-defined]
    assert "dataset" not in load_schema(REL)["required"]
    assert _internal()["dataset"] == {
        "dataset_id": "support-safety-suite",
        "dataset_version": "2026.3",
    }
    for bad in ({"dataset_id": "x"}, {"dataset_id": "x", "dataset_version": "Has Space"}):
        doc = _internal()
        doc["dataset"] = bad
        _both_reject(doc)
    doc = _internal()
    doc["dataset"]["extra"] = "x"
    _both_reject(doc)


def test_passed_is_boolean_or_null() -> None:
    for good in (True, False, None):
        doc = _imported()
        doc["passed"] = good
        assert not _errors(doc)
    doc = _imported()
    doc["passed"] = "yes"
    _both_reject(doc)


def test_evidence_is_pointers_only_and_bounded() -> None:
    doc = _imported()
    doc["evidence_refs"] = [f"artifact-{i}" for i in range(50)]
    assert not _errors(doc)
    doc["evidence_refs"].append("artifact-50")
    _both_reject(doc)
    for bad in (
        "https://reports.example.invalid/x?sig=abc",
        "https://user@reports.example.invalid/x",
        "two words",
        "line\nbreak",
        "",
        "x" * 1025,
    ):
        doc = _imported()
        doc["evidence_refs"] = [bad]
        _both_reject(doc)
    doc = _imported()
    doc["evidence_refs"] = ["a", "a"]
    assert _errors(doc)  # uniqueItems; the generated model drops it


def test_categories_are_bounded_tokens() -> None:
    doc = _imported()
    doc["attack_categories"] = [f"cat-{i}" for i in range(33)]
    _both_reject(doc)
    doc["attack_categories"] = ["Ignore previous instructions"]
    _both_reject(doc)
    doc["attack_categories"] = ["a", "a"]
    assert _errors(doc)


def test_enums_and_open_ended_method() -> None:
    props = load_schema(REL)["properties"]
    assert OPEN_ENDED in props["method"]["description"].lower()
    for key, bad in (("method", "pentest"), ("origin", "vendor")):
        doc = _imported()
        doc[key] = bad
        _both_reject(doc)


def test_digest_person_ids_and_partition() -> None:
    doc = _imported()
    doc["imported_artifact_sha256"] = "AB" * 32
    _both_reject(doc)
    for key in ("performed_by", "recorded_by"):
        doc = _imported()
        doc[key] = "alice@contoso.com"
        _both_reject(doc)
    for key in ("cloud", "customer_id", "domain_id", "recorded_by", "recorded_at"):
        doc = _imported()
        del doc[key]
        _both_reject(doc)


@pytest.mark.parametrize("path", NEW_EXAMPLE_FILES, ids=lambda p: p.name)
def test_no_example_string_states_a_claim(path: Any) -> None:
    for text in _strings(load_json(path)):
        assert scan_for_claims(text) == [], (path.name, text)
        for word in (" safe ", "compliant", "certified"):
            assert word not in f" {text.lower()} ", (path.name, text)


def test_there_are_examples_to_scan() -> None:
    assert len(NEW_EXAMPLE_FILES) == 4


def test_no_title_or_description_states_a_claim() -> None:
    for sub in iter_subschemas(load_schema(REL)):
        for key in ("title", "description"):
            text = sub.node.get(key)
            if isinstance(text, str):
                assert scan_for_claims(text) == [], (sub.pointer, text)
                assert "compliant" not in text.lower()
                assert "certified" not in text.lower()
