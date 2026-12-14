"""Risk register and registration check contracts (PRP-110 item 4).

AiSystem, RiskTierDetermination, ImpactAssessment, SystemCard, Attestation and the CI
RegistrationCheckRequest/Response. Rules the generated Pydantic model drops (``uniqueItems``,
the request's ``anyOf`` subject rule) are pinned inline against the JSON Schema. The PRP-56
claims scanner runs over every string of every new example and over the new descriptions.
Nothing here diffs against the v1 baseline snapshot.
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
from validators import check_registration_check_subject

SYSTEM = "risk/v1/ai-system.schema.json"
TIER = "risk/v1/risk-tier.schema.json"
ASSESSMENT = "risk/v1/impact-assessment.schema.json"
CARD = "risk/v1/system-card.schema.json"
ATTESTATION = "risk/v1/attestation.schema.json"
REQUEST = "policy/v1/registration-check-request.schema.json"
RESPONSE = "policy/v1/registration-check-response.schema.json"
NEW_SCHEMAS = (SYSTEM, TIER, ASSESSMENT, CARD, ATTESTATION, REQUEST, RESPONSE)
TITLES = {
    SYSTEM: "AiSystem",
    TIER: "RiskTierDetermination",
    ASSESSMENT: "ImpactAssessment",
    CARD: "SystemCard",
    ATTESTATION: "Attestation",
    REQUEST: "RegistrationCheckRequest",
    RESPONSE: "RegistrationCheckResponse",
}
RISK_EXAMPLES = SCHEMA_ROOT / "risk" / "v1" / "examples"
POLICY_EXAMPLES = SCHEMA_ROOT / "policy" / "v1" / "examples"
NEW_EXAMPLE_FILES = (
    *sorted(RISK_EXAMPLES.glob("*/*.json")),
    *sorted(POLICY_EXAMPLES.glob("*/registration-check-*.json")),
)
OPEN_ENDED = "open-ended: readers must tolerate unknown values"
PERSON = "commercial:contoso:entra:person:p-" + "0123456789abcdef" * 4


def _ex(name: str, base: Any = RISK_EXAMPLES) -> dict[str, Any]:
    return copy.deepcopy(load_json(base / "valid" / name))


def _system() -> dict[str, Any]:
    return _ex("ai-system.support-assistant.json")


def _tier() -> dict[str, Any]:
    return _ex("risk-tier.internal-minimal.json")


_APPROVAL = {
    "review_item_id": "review-0001",
    "approved_at": "2026-12-02T09:00:00Z",
    "audit_id": "0b6c1a52-5d7e-4c3a-9a55-2f0c2f1e8d11",
}


def _assessment() -> dict[str, Any]:
    return _ex("impact-assessment.draft.json")


def _card() -> dict[str, Any]:
    return _ex("system-card.agent-card.json")


def _attestation() -> dict[str, Any]:
    return _ex("attestation.pending.json")


def _request() -> dict[str, Any]:
    return _ex("registration-check-request.pipeline.json", POLICY_EXAMPLES)


def _response() -> dict[str, Any]:
    return _ex("registration-check-response.warn.json", POLICY_EXAMPLES)


def _errors(rel: str, doc: Any) -> list[Any]:
    return list(schema_errors(rel, doc))


def _both_reject(rel: str, doc: Any) -> None:
    assert _errors(rel, doc)
    with pytest.raises(ValidationError):
        model_for(rel).model_validate(doc)


def _strings(node: Any) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


# ------------------------------------------------------------------ shape, titles, examples


@pytest.mark.parametrize("rel", NEW_SCHEMAS)
def test_titles_and_closed_objects(rel: str) -> None:
    schema = load_schema(rel)
    assert schema["title"] == TITLES[rel]
    for sub in iter_subschemas(schema):
        if sub.node.get("type") == "object" or "properties" in sub.node:
            if not sub.under_conditional and not sub.pointer.startswith("/anyOf/"):
                assert sub.node.get("additionalProperties") is False, (rel, sub.pointer)
    for name, node in schema.get("$defs", {}).items():
        assert node.get("title"), (rel, name)


@pytest.mark.parametrize(
    ("rel", "factory"),
    [
        (SYSTEM, _system),
        (TIER, _tier),
        (ASSESSMENT, _assessment),
        (CARD, _card),
        (ATTESTATION, _attestation),
        (REQUEST, _request),
        (RESPONSE, _response),
    ],
)
def test_valid_examples_validate_in_both_models(rel: str, factory: Any) -> None:
    doc = factory()
    assert not _errors(rel, doc)
    model_for(rel).model_validate(doc)


@pytest.mark.parametrize("rel", NEW_SCHEMAS)
def test_no_guard_name_or_credential_like_property(rel: str) -> None:
    schema = load_schema(rel)
    assert guard_name_findings(schema) == []
    assert governance_credential_findings(rel) == []


# ------------------------------------------------------------------ wording (PRP-56 scanner)


def test_there_are_new_examples_to_scan() -> None:
    assert len(NEW_EXAMPLE_FILES) >= 14


@pytest.mark.parametrize("path", NEW_EXAMPLE_FILES, ids=lambda p: p.name)
def test_no_example_string_states_a_claim(path: Any) -> None:
    for text in _strings(load_json(path)):
        assert scan_for_claims(text) == [], (path.name, text)
        lowered = text.lower()
        for word in ("compliant", "certified", "high-risk", "high risk", "legally"):
            assert word not in lowered, (path.name, text)


@pytest.mark.parametrize("rel", NEW_SCHEMAS)
def test_no_title_or_description_states_a_claim(rel: str) -> None:
    for sub in iter_subschemas(load_schema(rel)):
        for key in ("title", "description"):
            text = sub.node.get(key)
            if isinstance(text, str):
                assert scan_for_claims(text) == [], (rel, sub.pointer, text)
                lowered = text.lower()
                for word in ("compliant", "certified", "high-risk", "legally classified"):
                    assert word not in lowered, (rel, sub.pointer, text)


def test_scanner_would_catch_a_claim() -> None:
    assert scan_for_claims("The system is compliant with the framework.")
    assert scan_for_claims("This agent is certified.")


# ------------------------------------------------------------------ RiskTierDetermination


def test_tier_requires_person_and_questionnaire() -> None:
    for name in ("determined_by", "questionnaire_id", "questionnaire_version"):
        doc = _tier()
        del doc[name]
        _both_reject(TIER, doc)
        assert name in load_schema(TIER)["required"]


def test_tier_determined_by_must_be_a_person_id() -> None:
    for bad in ("alice@contoso.com", "commercial:contoso:foundry:agent:support-bot", None, ""):
        doc = _tier()
        doc["determined_by"] = bad
        _both_reject(TIER, doc)


def test_tier_description_is_a_recorded_determination_not_a_classification() -> None:
    schema = load_schema(TIER)
    text = schema["description"].lower()
    assert "customer's own recorded determination" in text
    assert "never states a legal classification" in text
    assert "placeholders" in text
    assert "prp-128" in text
    tier = schema["properties"]["tier"]
    assert OPEN_ENDED in tier["description"].lower()
    assert "placeholders" in tier["description"].lower()
    assert OPEN_ENDED in schema["properties"]["framework"]["description"].lower()


def test_tier_tokens_and_answers_are_bounded() -> None:
    assert load_schema(TIER)["properties"]["tier"]["enum"] == [
        "prohibited",
        "high",
        "limited",
        "minimal",
        "not_determined",
    ]
    doc = _tier()
    doc["answers"] = [{"question_id": f"q-{i}", "answer": "yes"} for i in range(100)]
    assert not _errors(TIER, doc)
    doc["answers"].append({"question_id": "q-x", "answer": "yes"})
    _both_reject(TIER, doc)
    doc = _tier()
    doc["answers"][0]["note"] = "x" * 501
    _both_reject(TIER, doc)
    doc = _tier()
    doc["answers"][0]["answer"] = "maybe"
    _both_reject(TIER, doc)


def test_tier_carries_the_partition_fields() -> None:
    for name in ("cloud", "customer_id", "domain_id"):
        doc = _tier()
        del doc[name]
        _both_reject(TIER, doc)


# ------------------------------------------------------------------ ImpactAssessment


def test_assessment_sections_use_narrative_not_response() -> None:
    section = load_schema(ASSESSMENT)["$defs"]["section"]
    assert "narrative" in section["properties"]
    assert "response" not in section["properties"]
    doc = _assessment()
    doc["sections"][0]["response"] = doc["sections"][0].pop("narrative")
    _both_reject(ASSESSMENT, doc)


def test_assessment_narrative_bounds() -> None:
    doc = _assessment()
    doc["sections"][0]["narrative"] = "x" * 8000
    assert not _errors(ASSESSMENT, doc)
    doc["sections"][0]["narrative"] = "x" * 8001
    _both_reject(ASSESSMENT, doc)


def test_assessment_section_and_status_limits() -> None:
    doc = _assessment()
    doc["sections"] = [copy.deepcopy(doc["sections"][0]) for _ in range(51)]
    _both_reject(ASSESSMENT, doc)
    doc = _assessment()
    doc["sections"][0]["title"] = ""
    _both_reject(ASSESSMENT, doc)
    doc = _assessment()
    doc["sections"][0]["title"] = "x" * 201
    _both_reject(ASSESSMENT, doc)
    doc = _assessment()
    doc["sections"][0]["control_ids"] = [f"c{i}" for i in range(33)]
    _both_reject(ASSESSMENT, doc)
    for status in ("draft", "in_review", "approved", "rejected", "superseded"):
        doc = _assessment()
        doc["status"] = status
        if status == "approved":
            doc.update(_APPROVAL)
        assert not _errors(ASSESSMENT, doc)
    doc = _assessment()
    doc["status"] = "done"
    _both_reject(ASSESSMENT, doc)


def test_assessment_carries_the_delta_fields() -> None:
    for name in ("cloud", "customer_id", "domain_id", "authored_by", "created_at", "updated_at"):
        doc = _assessment()
        del doc[name]
        _both_reject(ASSESSMENT, doc)
    doc = _assessment()
    doc["authored_by"] = "alice@contoso.com"
    _both_reject(ASSESSMENT, doc)


def test_assessment_unique_control_ids_inline() -> None:
    doc = _assessment()
    doc["sections"][0]["control_ids"] = ["a", "a"]
    assert _errors(ASSESSMENT, doc)  # uniqueItems is dropped by the generated model


# ------------------------------------------------------------------ AiSystem


def test_ai_system_members_are_limited_to_three_entity_types() -> None:
    doc = _system()
    doc["member_ids"] = ["commercial:contoso:foundry:tool:search"]
    _both_reject(SYSTEM, doc)
    doc["member_ids"] = ["commercial:contoso:foundry:agent_version:bot/v1"]
    assert not _errors(SYSTEM, doc)
    doc["member_ids"] = []
    _both_reject(SYSTEM, doc)
    doc["member_ids"] = [f"commercial:contoso:foundry:agent:bot-{i}" for i in range(65)]
    _both_reject(SYSTEM, doc)
    doc["member_ids"] = ["commercial:contoso:foundry:agent:bot"] * 2
    assert _errors(SYSTEM, doc)  # uniqueItems, inline


def test_ai_system_owner_and_text_bounds() -> None:
    doc = _system()
    doc["owner_ids"] = ["bob@contoso.com"]
    _both_reject(SYSTEM, doc)
    doc = _system()
    doc["intended_use"] = "x" * 2000
    assert not _errors(SYSTEM, doc)
    doc["intended_use"] = "x" * 2001
    _both_reject(SYSTEM, doc)
    doc = _system()
    doc["state"] = "approved"
    _both_reject(SYSTEM, doc)
    doc = _system()
    doc["current_determination_id"] = None
    assert not _errors(SYSTEM, doc)


# ------------------------------------------------------------------ SystemCard


def test_system_card_scope_note_is_a_reason_code() -> None:
    doc = _card()
    doc["scope_note"] = "source_out_of_scope"
    assert not _errors(CARD, doc)
    model_for(CARD).model_validate(doc)
    for bad in ("Source was hidden from you", "x" * 65):
        doc["scope_note"] = bad
        _both_reject(CARD, doc)
    doc = _card()
    del doc["scope_note"]
    assert model_for(CARD).model_validate(doc).scope_note is None


def test_system_card_field_limits_and_digest() -> None:
    doc = _card()
    doc["fields"][0]["value"] = "x" * 2000
    assert not _errors(CARD, doc)
    doc["fields"][0]["value"] = "x" * 2001
    _both_reject(CARD, doc)
    doc = _card()
    doc["fields"] = [copy.deepcopy(doc["fields"][0]) for _ in range(101)]
    _both_reject(CARD, doc)
    doc = _card()
    doc["export_sha256"] = "AB" * 32
    _both_reject(CARD, doc)
    doc = _card()
    doc["card_kind"] = "dataset_card"
    _both_reject(CARD, doc)
    doc = _card()
    doc["subject_id"] = "commercial:contoso:foundry:tool:search"
    _both_reject(CARD, doc)


def test_system_card_not_recorded_field_has_no_value_inline() -> None:
    doc = _card()
    field = {"field_id": "owner", "value": None, "source_kind": "not_recorded", "source_ref": None}
    doc["fields"] = [field]
    assert not _errors(CARD, doc)
    for name, value in (("value", "Support team"), ("source_ref", "owner:x")):
        doc["fields"] = [{**field, name: value}]
        assert _errors(CARD, doc), name


# ------------------------------------------------------------------ Attestation


STATEMENT = {
    "statement_code": "still_owned",
    "attested_by": "commercial:contoso:entra:person:p-" + "ab" * 32,
    "attested_at": "2026-12-05T09:00:00Z",
}
#: The rules below are if/then pins: the generated model drops them, so PRP-130 enforces them too.


def test_attested_record_carries_the_whole_statement_inline() -> None:
    doc = {**_attestation(), "status": "attested", **STATEMENT}
    assert not _errors(ATTESTATION, doc)
    model_for(ATTESTATION).model_validate(doc)
    for name in STATEMENT:
        assert _errors(ATTESTATION, {**doc, name: None}), name


@pytest.mark.parametrize("status", ["pending", "overdue", "waived"])
def test_unanswered_obligation_never_carries_a_statement_inline(status: str) -> None:
    doc = {**_attestation(), "status": status}
    assert not _errors(ATTESTATION, doc)
    model_for(ATTESTATION).model_validate(doc)
    for name, value in STATEMENT.items():
        assert _errors(ATTESTATION, {**doc, name: value}), name


@pytest.mark.parametrize(
    ("kind", "entity", "accepted"),
    [
        ("owner_recertification", "owner", True),
        ("owner_recertification", "agent", False),
        ("agent_attestation", "agent", True),
        ("agent_attestation", "agent_version", True),
        ("agent_attestation", "owner", False),
    ],
)
def test_attestation_subject_follows_the_kind_inline(
    kind: str, entity: str, accepted: bool
) -> None:
    doc = {
        **_attestation(),
        "attestation_kind": kind,
        "subject_id": f"commercial:contoso:neurosphere:{entity}:x",
    }
    assert (not _errors(ATTESTATION, doc)) is accepted


def test_attestation_shape() -> None:
    for key, bad in (
        ("attestation_kind", "annual"),
        ("status", "done"),
        ("attested_by", "bob@contoso.com"),
        ("subject_id", "commercial:contoso:foundry:model_deployment:m"),
    ):
        doc = _attestation()
        doc[key] = bad
        _both_reject(ATTESTATION, doc)
    assert (
        OPEN_ENDED
        in load_schema(ATTESTATION)["properties"]["statement_code"]["description"].lower()
    )


# ------------------------------------------------------------------ registration check


def test_request_needs_agent_or_agent_version_inline() -> None:
    doc = _request()
    assert not _errors(REQUEST, doc)
    assert check_registration_check_subject(doc) == []
    both_missing = _request()
    del both_missing["agent_version_id"]
    del both_missing["agent_id"]
    assert _errors(REQUEST, both_missing)  # the anyOf rule is in the JSON Schema
    assert check_registration_check_subject(both_missing)
    nulls = _request()
    nulls["agent_version_id"] = None
    assert check_registration_check_subject(nulls)  # null counts as absent
    agent_only = _request()
    del agent_only["agent_version_id"]
    agent_only["agent_id"] = "commercial:contoso:foundry:agent:support-bot"
    assert not _errors(REQUEST, agent_only)
    assert check_registration_check_subject(agent_only) == []


def test_request_rejects_scope_and_content_keys_and_bad_pipeline() -> None:
    for key in ("cloud", "customer_id", "domain_id", "prompt"):
        doc = _request()
        doc[key] = "x"
        _both_reject(REQUEST, doc)
    for run_ref in ("", "a b", "a?b", "x" * 257):
        doc = _request()
        doc["pipeline"]["run_ref"] = run_ref
        _both_reject(REQUEST, doc)
    doc = _request()
    doc["pipeline"]["provider"] = "gitlab"
    _both_reject(REQUEST, doc)
    doc = _request()
    del doc["environment"]
    _both_reject(REQUEST, doc)


@pytest.mark.parametrize("result", ["pass", "warn", "fail"])
@pytest.mark.parametrize("code", [0, 1, 2])
def test_response_exit_code_is_pinned_to_the_result_inline(result: str, code: int) -> None:
    """A failed check can never exit 0 (the generated model drops the pin; PRP-129 repeats it)."""
    allowed = {"pass": {0}, "warn": {0, 2}, "fail": {1}}[result]
    doc = {**_response(), "result": result, "exit_code": code}
    if result == "fail":
        doc["checks"] = [{**doc["checks"][0], "status": "fail"}]
    assert (not _errors(RESPONSE, doc)) is (code in allowed)
    model_for(RESPONSE).model_validate(doc)


def test_request_ids_are_limited_to_their_entity_type() -> None:
    for name, entity in (("agent_id", "tool"), ("agent_version_id", "agent")):
        doc = _request()
        doc[name] = f"commercial:contoso:foundry:{entity}:x"
        _both_reject(REQUEST, doc)


@pytest.mark.parametrize("code", [-1, 3, 255, 1.5, "0", None, True])
def test_response_exit_code_rejects_everything_else(code: Any) -> None:
    doc = _response()
    doc["exit_code"] = code
    assert _errors(RESPONSE, doc)


def test_response_check_limits() -> None:
    doc = _response()
    doc["checks"] = [copy.deepcopy(doc["checks"][0]) for _ in range(17)]
    _both_reject(RESPONSE, doc)
    doc = _response()
    doc["checks"][0]["check"] = "licensed"
    _both_reject(RESPONSE, doc)
    doc = _response()
    doc["checks"][0]["status"] = "ok"
    _both_reject(RESPONSE, doc)
    doc = _response()
    doc["checks"][0]["reason_code"] = "Free text reason"
    _both_reject(RESPONSE, doc)
    doc = _response()
    doc["result"] = "unknown"
    _both_reject(RESPONSE, doc)
