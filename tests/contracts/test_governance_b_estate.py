"""Estate usage and finding kinds (PRP-110 item 3).

UsageReport (aggregates only, unknown is null) and the three advisory recommendation kinds
``shadow_ai_finding``, ``unused_entitlement`` and ``excess_write_entitlement``. Nothing here
diffs against the v1 baseline snapshot.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from contract_support import SCHEMA_ROOT, load_json, load_schema, model_for, schema_errors
from pydantic import ValidationError

USAGE = "estate/v1/usage-report.schema.json"
RECOMMENDATION = "recommendations/v1/recommendation.schema.json"
ESTATE_EXAMPLES = SCHEMA_ROOT / "estate" / "v1" / "examples"
REC_EXAMPLES = SCHEMA_ROOT / "recommendations" / "v1" / "examples"
NEW_KINDS = ("shadow_ai_finding", "unused_entitlement", "excess_write_entitlement")
OLD_FINDING_KINDS = ("configuration_finding", "unregistered_ai_resource")


def _report() -> dict[str, Any]:
    return copy.deepcopy(
        load_json(ESTATE_EXAMPLES / "valid" / "usage-report.github-copilot-month.json")
    )


def _finding(kind: str) -> dict[str, Any]:
    doc = copy.deepcopy(
        load_json(REC_EXAMPLES / "valid" / "recommendation.configuration-finding.json")
    )
    doc["kind"] = kind
    return doc


def _errors(rel: str, doc: Any) -> list[Any]:
    return list(schema_errors(rel, doc))


# ------------------------------------------------------------------ UsageReport


def test_usage_report_validates_and_keeps_unknown_as_null() -> None:
    doc = _report()
    assert not _errors(USAGE, doc)
    model_for(USAGE).model_validate(doc)
    values = {m["metric"]: m["value"] for m in doc["metrics"]}
    assert values["seats_active"] is None
    assert values["suggestions_accepted"] == 0


def test_usage_report_title_and_description_record_the_rules() -> None:
    schema = load_schema(USAGE)
    assert schema["title"] == "UsageReport"
    text = schema["description"].lower()
    assert "unknown is null, never 0" in text
    assert "only aggregates are stored" in text
    value = schema["$defs"]["metric"]["properties"]["value"]
    assert value["type"] == ["number", "null"]
    assert value["minimum"] == 0


@pytest.mark.parametrize("bad", [-1, -0.01])
def test_negative_metric_value_is_rejected(bad: float) -> None:
    doc = _report()
    doc["metrics"][0]["value"] = bad
    assert _errors(USAGE, doc)
    with pytest.raises(ValidationError):
        model_for(USAGE).model_validate(doc)


def test_metric_value_accepts_zero_null_and_fractions() -> None:
    for good in (0, None, 12.5):
        doc = _report()
        doc["metrics"][0]["value"] = good
        assert not _errors(USAGE, doc)
        model_for(USAGE).model_validate(doc)


def test_metric_value_must_be_present() -> None:
    doc = _report()
    del doc["metrics"][0]["value"]
    assert _errors(USAGE, doc)


def test_metrics_are_capped_at_64() -> None:
    doc = _report()
    doc["metrics"] = [copy.deepcopy(doc["metrics"][0]) for _ in range(64)]
    assert not _errors(USAGE, doc)
    doc["metrics"].append(copy.deepcopy(doc["metrics"][0]))
    assert _errors(USAGE, doc)
    with pytest.raises(ValidationError):
        model_for(USAGE).model_validate(doc)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("source_system",), "Copilot"),
        (("granularity",), "hour"),
        (("metrics", 0, "unit"), "dollars"),
        (("metrics", 0, "metric"), "Seats"),
        (("metrics", 3, "currency"), "usd"),
        (("metrics", 3, "currency"), "US"),
        (("metrics", 2, "feature"), "Code Completion!"),
    ],
)
def test_bad_enum_and_token_shapes_are_rejected(path: tuple[Any, ...], value: Any) -> None:
    doc = _report()
    node: Any = doc
    for part in path[:-1]:
        node = node[part]
    node[path[-1]] = value
    assert _errors(USAGE, doc)
    with pytest.raises(ValidationError):
        model_for(USAGE).model_validate(doc)


def test_every_documented_source_system_validates() -> None:
    for system in (
        "m365_copilot",
        "copilot_studio",
        "github_copilot",
        "cursor",
        "openai_enterprise",
        "anthropic_claude",
        "claude_code",
        "other",
    ):
        doc = _report()
        doc["source_system"] = system
        assert not _errors(USAGE, doc)


def test_usage_report_is_closed_and_has_no_per_user_member() -> None:
    doc = _report()
    doc["user_id"] = "x"
    assert _errors(USAGE, doc)
    doc = _report()
    doc["metrics"][0]["user_id"] = "x"
    assert _errors(USAGE, doc)


def test_open_ended_enums_say_so() -> None:
    schema = load_schema(USAGE)
    marker = "open-ended: readers must tolerate unknown values"
    assert marker in schema["properties"]["source_system"]["description"].lower()
    assert marker in schema["$defs"]["metric"]["properties"]["metric"]["description"].lower()


# ------------------------------------------------------------------ recommendation kinds


def test_new_kinds_are_appended_in_order() -> None:
    kinds = load_schema(RECOMMENDATION)["properties"]["kind"]["enum"]
    assert kinds[-5:] == [*OLD_FINDING_KINDS, *NEW_KINDS]


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_new_kinds_validate_sufficient_without_score(kind: str) -> None:
    doc = _finding(kind)
    assert "score" not in doc
    assert doc["evidence_status"] == "sufficient"
    assert not _errors(RECOMMENDATION, doc)
    model_for(RECOMMENDATION).model_validate(doc)


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_new_kinds_reject_non_advisory_and_statistical(kind: str) -> None:
    doc = _finding(kind)
    doc["advisory"] = False
    assert _errors(RECOMMENDATION, doc)
    doc = _finding(kind)
    doc["method"] = "statistical"
    assert _errors(RECOMMENDATION, doc)
    doc = _finding(kind)
    doc["method"] = "ml"
    assert _errors(RECOMMENDATION, doc)


@pytest.mark.parametrize("kind", [*OLD_FINDING_KINDS, *NEW_KINDS])
def test_finding_kinds_stay_pinned_together(kind: str) -> None:
    doc = _finding(kind)
    doc["advisory"] = False
    assert _errors(RECOMMENDATION, doc)


def test_cost_spike_without_score_is_still_rejected() -> None:
    doc = _finding("cost_spike")
    assert "score" not in doc
    assert _errors(RECOMMENDATION, doc)


def test_new_kinds_still_reject_a_score_when_evidence_is_insufficient() -> None:
    doc = _finding("shadow_ai_finding")
    doc["evidence_status"] = "insufficient_evidence"
    doc["score"] = 0.5
    assert _errors(RECOMMENDATION, doc)


def test_kind_labels_cover_the_new_kinds() -> None:
    from contract_support import REPO_ROOT

    text = (REPO_ROOT / "frontend/src/features/recommendations/strings.ts").read_text(
        encoding="utf-8"
    )
    assert 'shadow_ai_finding: "Shadow AI finding"' in text
    assert 'unused_entitlement: "Unused entitlement"' in text
    assert 'excess_write_entitlement: "Write entitlement used read-only"' in text
