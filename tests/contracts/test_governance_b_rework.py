"""PRP-110 review rework: pointer grammars, person ids, state pins, cloud prefixes, additions.

Every rule is pinned inline against the JSON Schema (refused and accepted document). Where the
generated Pydantic model keeps the rule (a pattern, a bound, a required field, an enum) the model
is checked too; the rules the generator drops (if/then/else, contains, ``not``, anyOf-required)
are listed in ``MODEL_DROPS`` and stay enforced by the schema and by the consumer PRPs in core.
Nothing here diffs against the v1 baseline snapshot.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from contract_support import SCHEMA_ROOT, load_json, model_for, schema_errors
from pydantic import ValidationError

AREA = SCHEMA_ROOT
SAFETY = "evaluation/v1/safety-evaluation-record.schema.json"
SYSTEM = "risk/v1/ai-system.schema.json"
TIER = "risk/v1/risk-tier.schema.json"
ASSESSMENT = "risk/v1/impact-assessment.schema.json"
CARD = "risk/v1/system-card.schema.json"
ATTESTATION = "risk/v1/attestation.schema.json"
REQUEST = "policy/v1/registration-check-request.schema.json"
RESPONSE = "policy/v1/registration-check-response.schema.json"
USAGE = "estate/v1/usage-report.schema.json"
RULE = "incidents/v1/alert-rule.schema.json"
INCIDENT = "incidents/v1/incident.schema.json"
ENTRY = "incidents/v1/incident-timeline-entry.schema.json"
TICKET = "incidents/v1/ticket-ref.schema.json"
ENTITLEMENT = "catalog/v1/entitlement.schema.json"
GROUNDING = "catalog/v1/grounding_source.schema.json"
LABELS = "catalog/v1/label_mapping.schema.json"
LINEAGE = "catalog/v1/lineage_edge_export.schema.json"

# Rules the generated Pydantic models drop (JSON Schema only; core repeats them in the consumer
# PRPs).
MODEL_DROPS = (
    "T1 impact-assessment approval state",
    "T3 risk-tier answers minItems unless not_determined",
    "T4 system-card value/source_ref presence, card_kind subject kind",
    "T5 registration-check-response pass/fail check contents",
    "T6 registration-check-request typed anyOf branches",
    "T7 usage-report unit/currency pins",
    "T8 external asset ref user:password@ (not)",
    "T9 incident acknowledged_at",
    "T10 timeline status_from/status_to unless status_changed",
    "T11 alert-rule condition lists unless matching source",
    "T12 cloud prefix pins",
    "A2 tokens unit pin",
    "A3 value null when suppressed_below is set",
)

PERSON = "commercial:contoso:entra:person:p-" + "0123456789abcdef" * 4
SERVICE = "commercial:contoso:entra:principal:p-" + "0123456789abcdef" * 4
GOV_PERSON = "government:contoso:entra:person:p-" + "0123456789abcdef" * 4


def _ex(area: str, name: str) -> dict[str, Any]:
    return copy.deepcopy(load_json(AREA / area / "v1" / "examples" / "valid" / name))


def _safety() -> dict[str, Any]:
    return _ex("evaluation", "safety-evaluation-record.imported-red-team.json")


def _system() -> dict[str, Any]:
    return _ex("risk", "ai-system.support-assistant.json")


def _tier() -> dict[str, Any]:
    return _ex("risk", "risk-tier.internal-minimal.json")


def _assessment() -> dict[str, Any]:
    return _ex("risk", "impact-assessment.draft.json")


def _card() -> dict[str, Any]:
    return _ex("risk", "system-card.agent-card.json")


def _attestation() -> dict[str, Any]:
    return _ex("risk", "attestation.pending.json")


def _request() -> dict[str, Any]:
    return _ex("policy", "registration-check-request.pipeline.json")


def _response() -> dict[str, Any]:
    return _ex("policy", "registration-check-response.warn.json")


def _report() -> dict[str, Any]:
    return _ex("estate", "usage-report.github-copilot-month.json")


def _rule() -> dict[str, Any]:
    return _ex("incidents", "alert-rule.high-severity-violations.json")


def _incident() -> dict[str, Any]:
    return _ex("incidents", "incident.acknowledged.json")


def _entry() -> dict[str, Any]:
    return _ex("incidents", "incident-timeline-entry.status-changed.json")


def _repeat() -> dict[str, Any]:
    return _ex("incidents", "incident-timeline-entry.signal-repeated.json")


def _ticket() -> dict[str, Any]:
    return _ex("incidents", "ticket-ref.github-issue.json")


def _entitlement() -> dict[str, Any]:
    return _ex("catalog", "entitlement.data-read.json")


def _grounding() -> dict[str, Any]:
    return _ex("catalog", "grounding_source.external-labels.json")


def _labels() -> dict[str, Any]:
    return _ex("catalog", "label_mapping.purview-finance.json")


def _lineage() -> dict[str, Any]:
    return _ex("catalog", "lineage_edge_export.purview.json")


def _errors(rel: str, doc: Any) -> list[Any]:
    return list(schema_errors(rel, doc))


def _ok(rel: str, doc: Any) -> None:
    assert not _errors(rel, doc)
    model_for(rel).model_validate(doc)


def _schema_only_ok(rel: str, doc: Any) -> None:
    assert not _errors(rel, doc)


def _schema_bad(rel: str, doc: Any) -> None:
    """Refused by the schema; the generated model drops the rule."""
    assert _errors(rel, doc)


def _both_bad(rel: str, doc: Any) -> None:
    assert _errors(rel, doc)
    with pytest.raises(ValidationError):
        model_for(rel).model_validate(doc)


# ------------------------------------------------------------------ B1 evidence_refs

REF_ACCEPTED = [
    "https://reports.example.invalid/redteam/2026q4/summary",
    "evaluation:eval-2026-q4",
    "evaluation:ns:eval/7",
    "dataset:ds:support-golden@V2+b",
    "dataset:support-golden@1.0",
    "commercial:contoso:foundry:agent_version:support-bot/v3",
    "government:contoso:foundry:model_deployment:aoai/gpt-4o",
    "artifact-7f3a2b",
    "reports/2026/q4/summary.pdf",
]
REF_REFUSED = [
    "javascript:alert%281%29",
    "file:///c:/x",
    "http://h/x",
    "https://h/x#access_token=eyJabc",
    "https://h/x?sig=a",
    "https://u:p@h/x",
    "//evil.example/x",
    "artifact 7f3a",
    "artifact-7f3a\t",
    "artifact-7f3a\x07",
    "evaluation:eval 1",
    "dataset:ds@",
    "ftp:thing",
]


@pytest.mark.parametrize("ref", REF_ACCEPTED)
def test_evidence_ref_accepted(ref: str) -> None:
    doc = _safety()
    doc["evidence_refs"] = [ref]
    _ok(SAFETY, doc)


@pytest.mark.parametrize("ref", REF_REFUSED)
def test_evidence_ref_refused(ref: str) -> None:
    doc = _safety()
    doc["evidence_refs"] = [ref]
    _both_bad(SAFETY, doc)


def test_evidence_ref_trailing_newline_is_refused_by_the_model() -> None:
    doc = _safety()
    doc["evidence_refs"] = ["artifact-7f3a2b\n"]
    with pytest.raises(ValidationError):
        model_for(SAFETY).model_validate(doc)
    doc["evidence_refs"] = ["https://reports.example.invalid/a\n"]
    with pytest.raises(ValidationError):
        model_for(SAFETY).model_validate(doc)


# ------------------------------------------------------------------ B2 dataset_ref


@pytest.mark.parametrize(
    ("dataset_id", "version", "good"),
    [
        ("ds:support-golden", "V2+b", True),
        ("support-golden", "1.0.0", True),
        ("Upper", "1", False),
        ("ds support", "1", False),
        ("ds:ok", "v 2", False),
        ("ds:ok", "", False),
        ("-leading", "1", False),
    ],
)
def test_dataset_ref_uses_the_evaluation_result_patterns(
    dataset_id: str, version: str, good: bool
) -> None:
    doc = _safety()
    doc["dataset"] = {"dataset_id": dataset_id, "dataset_version": version}
    if good:
        _ok(SAFETY, doc)
    else:
        _both_bad(SAFETY, doc)


# ------------------------------------------------------------------ B3 person ids


def _set(doc: dict[str, Any], path: tuple[Any, ...], value: Any) -> dict[str, Any]:
    node: Any = doc
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return doc


PERSON_FIELDS = [
    (TIER, _tier, ("determined_by",)),
    (ATTESTATION, _attestation, ("attested_by",)),
    (ASSESSMENT, _assessment, ("authored_by",)),
    (SYSTEM, _system, ("owner_ids", 0)),
    (SAFETY, _safety, ("performed_by",)),
    (INCIDENT, _incident, ("owner_id",)),
]


@pytest.mark.parametrize(("rel", "factory", "path"), PERSON_FIELDS)
def test_person_fields_refuse_a_service_principal(
    rel: str, factory: Any, path: tuple[Any, ...]
) -> None:
    doc = factory()
    if rel == ATTESTATION:
        doc.update(
            status="attested",
            statement_code="still_owned",
            attested_at="2026-12-01T00:00:00Z",
        )
    _set(doc, path, PERSON)
    _ok(rel, doc)
    _set(doc, path, SERVICE)
    _both_bad(rel, doc)


def test_recorded_by_and_actor_id_stay_principals() -> None:
    doc = _safety()
    doc["recorded_by"] = SERVICE
    _ok(SAFETY, doc)
    entry = _entry()
    entry["actor_id"] = SERVICE
    _ok(ENTRY, entry)


# ------------------------------------------------------------------ T1 impact assessment states

APPROVAL = {
    "review_item_id": "review-0001",
    "approved_at": "2026-12-02T09:00:00Z",
    "audit_id": "0b6c1a52-5d7e-4c3a-9a55-2f0c2f1e8d11",
}


def test_assessment_approved_needs_review_approval_and_audit() -> None:
    doc = _assessment()
    doc.update(status="approved", **APPROVAL)
    _ok(ASSESSMENT, doc)
    for key in APPROVAL:
        bad = copy.deepcopy(doc)
        bad[key] = None
        _schema_bad(ASSESSMENT, bad)


@pytest.mark.parametrize("status", ["draft", "in_review", "rejected"])
def test_assessment_open_states_have_no_approval(status: str) -> None:
    doc = _assessment()
    doc["status"] = status
    _ok(ASSESSMENT, doc)
    for key in ("approved_at", "audit_id"):
        bad = copy.deepcopy(doc)
        bad[key] = APPROVAL[key]
        _schema_bad(ASSESSMENT, bad)
    # review_item_id may be set while a review is open or after a rejection
    doc["review_item_id"] = "review-0001"
    _ok(ASSESSMENT, doc)


def test_assessment_superseded_is_unconstrained() -> None:
    doc = _assessment()
    doc["status"] = "superseded"
    _ok(ASSESSMENT, doc)
    doc.update(APPROVAL)
    _ok(ASSESSMENT, doc)


# ------------------------------------------------------------------ T2 control ids


@pytest.mark.parametrize(
    ("control_id", "good"),
    [
        ("ctrl-human-review", True),
        ("nist.ai-rmf.govern-1", True),
        ("Upper", False),
        ("a:b", False),
        ("-x", False),
    ],
)
def test_assessment_control_ids_use_the_control_grammar(control_id: str, good: bool) -> None:
    doc = _assessment()
    doc["sections"][0]["control_ids"] = [control_id]
    if good:
        _ok(ASSESSMENT, doc)
    else:
        _both_bad(ASSESSMENT, doc)


# ------------------------------------------------------------------ T3 risk tier answers


def test_tier_needs_an_answer_unless_not_determined() -> None:
    doc = _tier()
    doc["answers"] = []
    _schema_bad(TIER, doc)
    doc["tier"] = "not_determined"
    _ok(TIER, doc)
    doc = _tier()
    _ok(TIER, doc)


# ------------------------------------------------------------------ T4 system card


def test_card_field_needs_value_and_source_unless_not_recorded() -> None:
    doc = _card()
    _ok(CARD, doc)
    for key in ("value", "source_ref"):
        bad = _card()
        bad["fields"][0][key] = None
        _schema_bad(CARD, bad)
    bad = _card()
    bad["fields"][1]["value"] = "x"
    _schema_bad(CARD, bad)


@pytest.mark.parametrize("ref", ["//evil.example/x", "javascript:alert", "https://h/x", "a b"])
def test_card_source_ref_is_a_record_pointer(ref: str) -> None:
    doc = _card()
    doc["fields"][0]["source_ref"] = ref
    _both_bad(CARD, doc)


@pytest.mark.parametrize(
    "ref",
    [
        "evaluation:eval-1",
        "commercial:contoso:foundry:agent:support-bot",
        "catalog/agent/a",
        "artifact-1",
    ],
)
def test_card_source_ref_accepts_record_pointers(ref: str) -> None:
    doc = _card()
    doc["fields"][0]["source_ref"] = ref
    _ok(CARD, doc)


def test_card_kind_pins_the_subject_kind() -> None:
    model_subject = "commercial:contoso:foundry:model_deployment:aoai/gpt-4o"
    doc = _card()
    doc["card_kind"] = "model_card"
    _schema_bad(CARD, doc)
    doc["subject_id"] = model_subject
    _ok(CARD, doc)
    doc["card_kind"] = "agent_card"
    _schema_bad(CARD, doc)
    doc["subject_id"] = "commercial:contoso:foundry:agent:support-bot"
    _ok(CARD, doc)


# ------------------------------------------------------------------ T5 registration response


def test_response_pass_needs_a_check() -> None:
    doc = {**_response(), "result": "pass", "exit_code": 0}
    _ok(RESPONSE, doc)
    doc["checks"] = []
    _schema_bad(RESPONSE, doc)
    assert not _errors(RESPONSE, {**doc, "result": "warn"})


def test_response_fail_needs_a_failing_check() -> None:
    doc = {**_response(), "result": "fail", "exit_code": 1}
    _schema_bad(RESPONSE, doc)
    doc["checks"] = []
    _schema_bad(RESPONSE, doc)
    doc["checks"] = [{**_response()["checks"][0], "status": "fail"}]
    _ok(RESPONSE, doc)


@pytest.mark.parametrize("ref", ["//evil.example/x", "javascript:alert", "http://h/x", "a b"])
def test_response_evidence_ref_is_a_record_pointer(ref: str) -> None:
    doc = _response()
    doc["checks"][0]["evidence_ref"] = ref
    _both_bad(RESPONSE, doc)


def test_response_evidence_ref_accepts_evaluation_prefix() -> None:
    doc = _response()
    doc["checks"][0]["evidence_ref"] = "evaluation:eval-1"
    _ok(RESPONSE, doc)


def test_record_pointer_def_documents_the_evaluation_prefix() -> None:
    common = load_json(AREA / "admin" / "v1" / "common.schema.json")
    pointer = common["$defs"]["record_pointer"]
    assert pointer["title"]
    assert "evaluation:" in pointer["description"]


# ------------------------------------------------------------------ T6 registration request


def test_request_ids_must_be_strings_but_may_be_given_together() -> None:
    doc = _request()
    _ok(REQUEST, doc)
    doc["agent_id"] = None
    doc["agent_version_id"] = None
    _schema_bad(REQUEST, doc)
    doc = _request()
    doc["agent_version_id"] = None
    doc["agent_id"] = None
    _schema_bad(REQUEST, doc)
    doc = _request()
    doc["agent_id"] = "commercial:contoso:foundry:agent:support-bot"
    _ok(REQUEST, doc)
    doc["agent_version_id"] = None
    _ok(REQUEST, doc)
    doc = _request()
    doc["agent_version_id"] = None
    doc["agent_id"] = "commercial:contoso:foundry:agent:support-bot"
    _ok(REQUEST, doc)


# ------------------------------------------------------------------ T7 usage report


def _metric(**kw: Any) -> dict[str, Any]:
    base = {
        "metric": "seats_assigned",
        "feature": None,
        "value": 5,
        "unit": "count",
        "currency": None,
    }
    return {**base, **kw}


def _with(metric: dict[str, Any]) -> dict[str, Any]:
    doc = _report()
    doc["metrics"] = [metric]
    return doc


def test_cost_needs_currency_unit() -> None:
    _ok(USAGE, _with(_metric(metric="cost", unit="currency", currency="USD", value=3.5)))
    _schema_bad(USAGE, _with(_metric(metric="cost", unit="count")))
    _schema_bad(USAGE, _with(_metric(metric="cost", unit="tokens")))


def test_non_currency_unit_has_null_currency() -> None:
    _schema_bad(USAGE, _with(_metric(currency="USD")))
    _schema_bad(USAGE, _with(_metric(metric="tokens", unit="tokens", currency="USD")))
    _ok(USAGE, _with(_metric()))


def test_currency_unit_with_a_value_needs_a_code() -> None:
    _schema_bad(USAGE, _with(_metric(metric="cost", unit="currency", value=3.5, currency=None)))
    _ok(USAGE, _with(_metric(metric="cost", unit="currency", value=None, currency=None)))
    both = _with(_metric(metric="cost", unit="currency", value=3.5, currency="usd"))
    _both_bad(USAGE, both)


# ------------------------------------------------------------------ A2 / A3 usage additions


def test_usage_metrics_gain_four_values_in_order() -> None:
    enum = load_json(AREA / USAGE)["$defs"]["metric"]["properties"]["metric"]["enum"]
    assert enum[-4:] == ["sign_ins", "consent_grants_admin", "consent_grants_user", "tokens"]
    assert enum[:9] == [
        "seats_assigned",
        "seats_active",
        "active_users",
        "interactions",
        "suggestions_shown",
        "suggestions_accepted",
        "lines_accepted",
        "agents_published",
        "cost",
    ]
    for name in ("sign_ins", "consent_grants_admin", "consent_grants_user"):
        _ok(USAGE, _with(_metric(metric=name, value=3)))


def test_tokens_metric_needs_the_tokens_unit() -> None:
    _ok(USAGE, _with(_metric(metric="tokens", unit="tokens", value=1000)))
    _schema_bad(USAGE, _with(_metric(metric="tokens", unit="count", value=1000)))


@pytest.mark.parametrize(
    ("floor", "good"),
    [
        (2, True),
        (5, True),
        (1000, True),
        (None, True),
        (1, False),
        (0, False),
        (1001, False),
        (2.5, False),
    ],
)
def test_suppressed_below_bounds(floor: Any, good: bool) -> None:
    doc = _with(_metric(value=None, suppressed_below=floor))
    if good:
        _ok(USAGE, doc)
    else:
        _both_bad(USAGE, doc)


def test_suppressed_below_means_no_value() -> None:
    _schema_bad(USAGE, _with(_metric(value=3, suppressed_below=5)))
    _ok(USAGE, _with(_metric(value=None, suppressed_below=5)))
    _ok(USAGE, _with(_metric(value=3, suppressed_below=None)))
    _ok(USAGE, _with(_metric(value=None, suppressed_below=None)))


def test_suppressed_below_defaults_to_null() -> None:
    doc = _with(_metric(value=None))
    model = model_for(USAGE).model_validate(doc)
    assert model.metrics[0].suppressed_below is None  # type: ignore[attr-defined]


# ------------------------------------------------------------------ T8 external asset refs

REF_VALID = [
    "/subscriptions/00000000-0000-4000-8000-0000000000aa/resourceGroups/rg-support",
    "abfss://container@account.dfs.core.windows.net/path",
    "mssql://server.database.windows.net/db/schema/table",
    "main.sales.orders",
    "Quarterly sales orders",
]
REF_BAD_CHARS = [
    "main.sales?x=1",
    "https://h/x?sig=a",
    "a\nb",
    "a\tb",
    "a\x00b",
    "a\x7fb",
]
REF_BAD_USERINFO = ["mssql://user:password@server/db", "https://u:p@h/x", "x//a:b@c", "svc:pw@host"]


def _entitlement_with(key: str, value: str) -> dict[str, Any]:
    doc = _entitlement()
    doc[key] = value
    return doc


def _grounding_with(value: str) -> dict[str, Any]:
    doc = _grounding()
    doc["external_labels"][0]["source_asset_ref"] = value
    return doc


def _lineage_with(value: str) -> dict[str, Any]:
    doc = _lineage()
    doc["edges"][0]["external_target_ref"] = value
    return doc


ASSET_REF_SETTERS = [
    (ENTITLEMENT, lambda v: _entitlement_with("scope_ref", v)),
    (ENTITLEMENT, lambda v: _entitlement_with("role_definition_ref", v)),
    (GROUNDING, _grounding_with),
    (LINEAGE, _lineage_with),
]


@pytest.mark.parametrize("value", REF_VALID)
@pytest.mark.parametrize("index", range(len(ASSET_REF_SETTERS)))
def test_asset_refs_keep_real_references(index: int, value: str) -> None:
    rel, build = ASSET_REF_SETTERS[index]
    _ok(rel, build(value))


@pytest.mark.parametrize("value", REF_BAD_CHARS)
@pytest.mark.parametrize("index", range(len(ASSET_REF_SETTERS)))
def test_asset_refs_refuse_query_and_control_characters(index: int, value: str) -> None:
    rel, build = ASSET_REF_SETTERS[index]
    _both_bad(rel, build(value))


@pytest.mark.parametrize("index", range(len(ASSET_REF_SETTERS)))
def test_asset_refs_refuse_a_trailing_newline_in_the_model(index: int) -> None:
    """Python's re lets $ match before a final newline, so only the Rust-regex model refuses it."""
    rel, build = ASSET_REF_SETTERS[index]
    with pytest.raises(ValidationError):
        model_for(rel).model_validate(build("trailing\n"))


@pytest.mark.parametrize("value", REF_BAD_USERINFO)
@pytest.mark.parametrize("index", range(len(ASSET_REF_SETTERS)))
def test_asset_refs_refuse_embedded_credentials_in_the_schema(index: int, value: str) -> None:
    rel, build = ASSET_REF_SETTERS[index]
    _schema_bad(rel, build(value))


# ------------------------------------------------------------------ T9 / T10 incidents


def test_acknowledged_incident_needs_acknowledged_at() -> None:
    doc = _incident()
    _ok(INCIDENT, doc)
    doc["acknowledged_at"] = None
    _schema_bad(INCIDENT, doc)
    doc["status"] = "open"
    _ok(INCIDENT, doc)


def test_timeline_status_fields_only_for_status_changed() -> None:
    _ok(ENTRY, _entry())
    doc = _repeat()
    _ok(ENTRY, doc)
    for key in ("status_from", "status_to"):
        bad = _repeat()
        bad[key] = "open"
        _schema_bad(ENTRY, bad)
    bad = _entry()
    bad["status_from"] = None
    _schema_bad(ENTRY, bad)
    note = _repeat()
    note.update(entry_kind="note", repeat_count=None, note="called the owner")
    _ok(ENTRY, note)
    note["status_to"] = "closed"
    _schema_bad(ENTRY, note)


# ------------------------------------------------------------------ T11 alert rule conditions

SOURCE_FOR = {
    "policy_ids": ("policy_violation", "model-allow-list"),
    "recommendation_kinds": ("recommendation", "configuration_finding"),
    "control_ids": ("control_failure", "ctrl-1"),
}


@pytest.mark.parametrize("key", list(SOURCE_FOR))
def test_condition_lists_need_their_source(key: str) -> None:
    source, item = SOURCE_FOR[key]
    doc = _rule()
    for other in SOURCE_FOR:
        doc["conditions"][other] = []
    doc["source"] = source
    doc["conditions"][key] = [item]
    _ok(RULE, doc)
    for wrong in (
        "budget_threshold",
        "capture_failure",
        *[s for s, _ in SOURCE_FOR.values() if s != source],
    ):
        bad = copy.deepcopy(doc)
        bad["source"] = wrong
        _schema_bad(RULE, bad)
    doc["conditions"][key] = []
    for wrong in ("budget_threshold", "capture_failure"):
        doc["source"] = wrong
        _ok(RULE, doc)


# ------------------------------------------------------------------ T12 cloud prefix pins

CLOUD_DOCS = [
    (SYSTEM, _system, "domain_id"),
    (TIER, _tier, "domain_id"),
    (ASSESSMENT, _assessment, "domain_id"),
    (ATTESTATION, _attestation, "domain_id"),
    (ATTESTATION, _attestation, "subject_id"),
    (SAFETY, _safety, "domain_id"),
    (SAFETY, _safety, "subject_id"),
    (USAGE, _report, "domain_id"),
    (LABELS, _labels, "domain_id"),
    (LINEAGE, _lineage, "domain_id"),
    (RULE, _rule, "domain_id"),
    (INCIDENT, _incident, "domain_id"),
    (INCIDENT, _incident, "subject_id"),
    (ENTRY, _entry, "domain_id"),
]


def _flip(value: str) -> str:
    return value.replace("commercial:", "government:", 1)


@pytest.mark.parametrize(("rel", "factory", "field"), CLOUD_DOCS)
def test_cloud_prefix_pins(rel: str, factory: Any, field: str) -> None:
    doc = factory()
    _ok(rel, doc)
    bad = copy.deepcopy(doc)
    bad[field] = _flip(bad[field])
    _schema_bad(rel, bad)


def test_system_member_ids_follow_the_cloud() -> None:
    doc = _system()
    doc["member_ids"][0] = _flip(doc["member_ids"][0])
    _schema_bad(SYSTEM, doc)


def test_incident_entities_and_nullable_subject_follow_the_cloud() -> None:
    doc = _incident()
    doc["affected_entity_ids"] = [_flip(doc["affected_entity_ids"][0])]
    _schema_bad(INCIDENT, doc)
    doc = _incident()
    doc["subject_id"] = None
    _ok(INCIDENT, doc)


def test_lineage_edges_follow_the_cloud() -> None:
    for key in ("source_id", "target_id"):
        doc = _lineage()
        doc["edges"][0][key] = _flip(doc["edges"][0][key])
        _schema_bad(LINEAGE, doc)


def test_government_documents_validate_with_government_ids() -> None:
    doc = _lineage()
    doc["cloud"] = "government"
    doc["domain_id"] = _flip(doc["domain_id"])
    for edge in doc["edges"]:
        edge["source_id"] = _flip(edge["source_id"])
        edge["target_id"] = _flip(edge["target_id"])
    _ok(LINEAGE, doc)
    rule = _rule()
    rule["cloud"] = "government"
    rule["domain_id"] = _flip(rule["domain_id"])
    _ok(RULE, rule)


# ------------------------------------------------------------------ A1 / A4


def test_lineage_edges_need_a_status() -> None:
    for status in ("asserted", "inferred", "curated"):
        doc = _lineage()
        doc["edges"][0]["status"] = status
        _ok(LINEAGE, doc)
    doc = _lineage()
    del doc["edges"][0]["status"]
    _both_bad(LINEAGE, doc)
    doc["edges"][0]["status"] = "guessed"
    _both_bad(LINEAGE, doc)


def test_incident_link_kind_budget() -> None:
    doc = _incident()
    doc["links"] = [{"link_kind": "budget", "ref": "budget-eng-2026"}]
    _ok(INCIDENT, doc)


# ------------------------------------------------------------------ trailing newline on the model


def test_trailing_newline_is_refused_by_the_models() -> None:
    ticket = _ticket()
    ticket["url"] = ticket["url"] + "\n"
    with pytest.raises(ValidationError):
        model_for(TICKET).model_validate(ticket)
    incident = _incident()
    incident["title"] = "Policy violation on support-bot\n"
    with pytest.raises(ValidationError):
        model_for(INCIDENT).model_validate(incident)


def test_model_drops_are_listed() -> None:
    assert len(MODEL_DROPS) == len(set(MODEL_DROPS))
