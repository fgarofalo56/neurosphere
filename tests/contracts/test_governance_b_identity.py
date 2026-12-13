"""Identity contracts (PRP-110 item 1).

WorkloadIdentity, RUNS_AS, ENTITLED_TO, Entitlement, the query additions, the EntityRevision
pin and the ``identity_entitlement`` policy rule. Conditionals and ``uniqueItems`` that the
generated Pydantic model drops (ADR-0004) are pinned inline against the JSON Schema. Nothing
here diffs against the v1 baseline snapshot.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from contract_support import SCHEMA_ROOT, load_json, load_schema, schema_errors
from pydantic import ValidationError

WORKLOAD = "catalog/v1/workload_identity.schema.json"
RUNS_AS = "catalog/v1/runs_as.schema.json"
ENTITLED = "catalog/v1/entitled_to.schema.json"
ENTITLEMENT = "catalog/v1/entitlement.schema.json"
REVISION = "catalog/v1/entity_revision.schema.json"
DEFINITION = "policy/v1/policy-definition.schema.json"
QUERY = "query/v1/structured-query.schema.json"
EXAMPLES = SCHEMA_ROOT / "catalog" / "v1" / "examples"
POLICY_VALID = SCHEMA_ROOT / "policy" / "v1" / "examples" / "valid"


def _ex(rel: str) -> dict[str, Any]:
    return copy.deepcopy(load_json(EXAMPLES / rel))


def _wi() -> dict[str, Any]:
    return _ex("valid/workload_identity.managed-identity-user.json")


def _runs_as() -> dict[str, Any]:
    return _ex("valid/runs_as.agent-version.json")


def _entitled() -> dict[str, Any]:
    return _ex("valid/entitled_to.two-entitlements.json")


def _errors(rel: str, doc: Any) -> list[Any]:
    return list(schema_errors(rel, doc))


def _pydantic(rel: str):
    from contract_support import model_for

    return model_for(rel)


# ------------------------------------------------------------------ WorkloadIdentity


def test_workload_identity_examples_validate() -> None:
    assert not _errors(WORKLOAD, _wi())
    _pydantic(WORKLOAD).model_validate(_wi())


def test_workload_identity_title_and_bounds() -> None:
    schema = load_schema(WORKLOAD)
    assert schema["title"] == "WorkloadIdentity"
    assert schema["additionalProperties"] is False
    assert "attributes" in schema["properties"]  # PRP-118 collection state


def test_workload_identity_minimal_has_null_defaults() -> None:
    doc = _wi()
    for key in ("client_id", "resource_id", "source_connector_id", "tags"):
        del doc[key]
    assert not _errors(WORKLOAD, doc)
    model = _pydantic(WORKLOAD).model_validate(doc)
    assert model.client_id is None
    assert model.resource_id is None


def test_workload_identity_accepts_attributes() -> None:
    doc = _wi()
    doc["attributes"] = {"collection_run": "run-1", "complete": True}
    assert not _errors(WORKLOAD, doc)


@pytest.mark.parametrize(
    "client_id",
    ["00000000-0000-4000-8000-00000000000A", "not-a-guid", "00000000000040008000000000000001"],
)
def test_client_id_must_be_a_lowercase_guid(client_id: str) -> None:
    doc = _wi()
    doc["client_id"] = client_id
    assert _errors(WORKLOAD, doc)
    with pytest.raises(ValidationError):
        _pydantic(WORKLOAD).model_validate(doc)


def test_workload_identity_has_no_credential_member() -> None:
    props = set(load_schema(WORKLOAD)["properties"])
    for name in props:
        assert not any(seg in name for seg in ("secret", "key", "token", "password", "cert"))


def test_workload_identity_id_must_use_its_type_segment() -> None:
    doc = _wi()
    doc["id"] = doc["id"].replace(":workload_identity:", ":service:")
    assert _errors(WORKLOAD, doc)


def test_identity_kind_is_open_ended_and_names_all_kinds() -> None:
    prop = load_schema(WORKLOAD)["properties"]["identity_kind"]
    assert prop["enum"] == [
        "app_registration",
        "service_principal",
        "managed_identity_system",
        "managed_identity_user",
        "entra_agent_id",
        "other",
    ]
    assert "open-ended: readers must tolerate unknown values" in prop["description"].lower()
    assert "PRP-118" in prop["description"]


# ------------------------------------------------------------------ RUNS_AS


def test_runs_as_validates_from_agent_version() -> None:
    assert not _errors(RUNS_AS, _runs_as())
    _pydantic(RUNS_AS).model_validate(_runs_as())


@pytest.mark.parametrize("source", ["agent", "agent_version", "tool", "service", "mcp_server"])
def test_runs_as_accepts_every_workload_source(source: str) -> None:
    doc = _runs_as()
    doc["source_id"] = f"commercial:contoso:foundry:{source}:x/y"
    assert not _errors(RUNS_AS, doc)


@pytest.mark.parametrize(
    "source", ["grounding_source", "grant", "workload_identity", "model_deployment"]
)
def test_runs_as_rejects_other_sources(source: str) -> None:
    doc = _runs_as()
    doc["source_id"] = f"commercial:contoso:foundry:{source}:x/y"
    assert _errors(RUNS_AS, doc)
    with pytest.raises(ValidationError):
        _pydantic(RUNS_AS).model_validate(doc)


def test_runs_as_target_must_be_a_workload_identity() -> None:
    doc = _runs_as()
    doc["target_id"] = "commercial:contoso:foundry:service:x"
    assert _errors(RUNS_AS, doc)


# ------------------------------------------------------------------ ENTITLED_TO / Entitlement


def test_entitled_to_validates_with_two_entitlements() -> None:
    doc = _entitled()
    assert len(doc["entitlements"]) == 2
    assert not _errors(ENTITLED, doc)
    _pydantic(ENTITLED).model_validate(doc)


def test_entitled_to_requires_entitlements() -> None:
    doc = _entitled()
    del doc["entitlements"]
    assert _errors(ENTITLED, doc)
    doc["entitlements"] = []
    assert _errors(ENTITLED, doc)
    with pytest.raises(ValidationError):
        _pydantic(ENTITLED).model_validate(doc)


def test_entitled_to_caps_entitlements_at_32() -> None:
    doc = _entitled()
    doc["entitlements"] = [copy.deepcopy(doc["entitlements"][0]) for _ in range(32)]
    assert not _errors(ENTITLED, doc)
    doc["entitlements"].append(copy.deepcopy(doc["entitlements"][0]))
    assert _errors(ENTITLED, doc)


@pytest.mark.parametrize(
    "target", ["grounding_source", "service", "model_deployment", "mcp_server"]
)
def test_entitled_to_targets(target: str) -> None:
    doc = _entitled()
    doc["target_id"] = f"commercial:contoso:foundry:{target}:x/y"
    assert not _errors(ENTITLED, doc)


def test_entitled_to_rejects_a_non_identity_source_or_agent_target() -> None:
    doc = _entitled()
    doc["source_id"] = "commercial:contoso:foundry:agent:x"
    assert _errors(ENTITLED, doc)
    doc = _entitled()
    doc["target_id"] = "commercial:contoso:foundry:agent:x"
    assert _errors(ENTITLED, doc)


def test_entitlement_data_read_validates() -> None:
    doc = _ex("valid/entitlement.data-read.json")
    assert doc["plane"] == "data"
    assert doc["access"] == "read"
    assert not _errors(ENTITLEMENT, doc)
    _pydantic(ENTITLEMENT).model_validate(doc)


@pytest.mark.parametrize("access", ["owner", "READ", ""])
def test_entitlement_access_is_closed(access: str) -> None:
    doc = _ex("valid/entitlement.data-read.json")
    doc["access"] = access
    assert _errors(ENTITLEMENT, doc)


def test_entitlement_defaults_and_bounds() -> None:
    doc = _ex("valid/entitlement.data-read.json")
    for key in ("role_definition_ref", "scope_ref", "valid_to", "access_reason"):
        del doc[key]
    assert not _errors(ENTITLEMENT, doc)
    model = _pydantic(ENTITLEMENT).model_validate(doc)
    assert model.valid_to is None
    assert model.access_reason is None
    for key in ("role_definition_ref", "scope_ref"):
        long = _ex("valid/entitlement.data-read.json")
        long[key] = "x" * 1025
        assert _errors(ENTITLEMENT, long)


@pytest.mark.parametrize("name", ["", " leading", "x" * 257, "bad;name"])
def test_entitlement_role_or_permission_pattern(name: str) -> None:
    doc = _ex("valid/entitlement.data-read.json")
    doc["role_or_permission"] = name
    assert _errors(ENTITLEMENT, doc)


def test_entitlement_access_reason_is_a_code_not_free_text() -> None:
    doc = _ex("valid/entitlement.data-read.json")
    doc["access_reason"] = "Unmapped role, mapped to admin"
    assert _errors(ENTITLEMENT, doc)
    doc["access_reason"] = "unmapped_role"
    assert not _errors(ENTITLEMENT, doc)


def test_entitlement_grant_kind_is_open_ended() -> None:
    prop = load_schema(ENTITLEMENT)["properties"]["grant_kind"]
    assert "open-ended: readers must tolerate unknown values" in prop["description"].lower()
    assert "declared" in prop["enum"]


# ------------------------------------------------------------------ enums, query, revision


def test_common_enums_gain_the_identity_values() -> None:
    common = load_schema("catalog/v1/common.schema.json")["$defs"]
    assert common["entity_type"]["enum"][-1] == "workload_identity"
    assert common["relation_type"]["enum"][-2:] == ["runs_as", "entitled_to"]
    assert len(common["entity_type"]["enum"]) == 15
    assert len(common["relation_type"]["enum"]) == 12


def test_query_accepts_the_entity_and_relations_and_twelve_relations() -> None:
    schema = load_schema(QUERY)
    entities = schema["$defs"]["catalog_entity"]["enum"]
    assert "workload_identity" in entities
    relations = schema["$defs"]["traversal"]["properties"]["relations"]
    assert relations["maxItems"] == 12
    assert {"runs_as", "entitled_to"} <= set(relations["items"]["enum"])
    assert len(relations["items"]["enum"]) == 12


def test_entity_revision_accepts_a_workload_identity_body() -> None:
    body = _wi()
    revision = {
        "schema_version": "1.0.0",
        "revision_id": body["id"] + "@1",
        "entity_id": body["id"],
        "entity_type": "workload_identity",
        "entity_version": 1,
        "previous_version": None,
        "cloud": "commercial",
        "customer_id": "contoso",
        "domain_id": body["domain_id"],
        "operation": "create",
        "recorded_at": "2026-12-01T08:00:00Z",
        "recorded_by": "commercial:contoso:neurosphere:person:p-7f3a9c21",
        "changed_fields": ["id"],
        "change_reason": "Initial registration.",
        "audit_id": None,
        "correlation_id": "corr-rev-identity",
        "body_sha256": "sha256:" + "a" * 64,
        "body": body,
    }
    assert not _errors(REVISION, revision)
    # The entity_type pin sends the body to WorkloadIdentity, so a service body is rejected.
    wrong = copy.deepcopy(revision)
    wrong["body"] = load_json(EXAMPLES / "valid" / "service.minimal-and-typical.json")
    assert _errors(REVISION, wrong)


# ------------------------------------------------------------------ identity_entitlement rule


def _definition() -> dict[str, Any]:
    return copy.deepcopy(load_json(POLICY_VALID / "policy-definition.identity-entitlement.json"))


def test_identity_entitlement_rule_validates() -> None:
    doc = _definition()
    assert doc["rules"][0]["kind"] == "identity_entitlement"
    assert not _errors(DEFINITION, doc)
    _pydantic(DEFINITION).model_validate(doc)


def test_rule_kind_appends_identity_entitlement_last() -> None:
    kinds = load_schema(DEFINITION)["$defs"]["rule_kind"]["enum"]
    assert kinds[-1] == "identity_entitlement"
    assert kinds[-2] == "registration_required"
    assert len(kinds) == 10


def test_identity_entitlement_params_are_pinned_to_the_kind() -> None:
    doc = _definition()
    doc["rules"][0]["params"] = {"entity_types": ["agent"], "grace_period_hours": 24}
    assert _errors(DEFINITION, doc)
    # And the other direction: its params under another kind.
    other = _definition()
    other["rules"][0]["kind"] = "registration_required"
    assert _errors(DEFINITION, other)


def test_identity_entitlement_params_bounds() -> None:
    for patch in (
        {"access": "owner"},
        {"plane": "network"},
        {"allowed_when": "always"},
        {"unused_for_days": 0},
        {"unused_for_days": 366},
        {"sensitivity_categories": ["pii"] * 2},
        {"sensitivity_categories": ["unknown"]},
        {"extra": 1},
    ):
        doc = _definition()
        doc["rules"][0]["params"].update(patch)
        assert _errors(DEFINITION, doc), patch
    doc = _definition()
    doc["rules"][0]["params"].update({"unused_for_days": None, "sensitivity_categories": []})
    assert not _errors(DEFINITION, doc)
    doc["rules"][0]["params"]["unused_for_days"] = 365
    assert not _errors(DEFINITION, doc)


def test_params_title_exists_and_pr99_example_still_validates() -> None:
    defs = load_schema(DEFINITION)["$defs"]
    assert "IdentityEntitlementParams" in {d.get("title") for d in defs.values()}
    old = copy.deepcopy(load_json(POLICY_VALID / "policy-definition.all-kinds.json"))
    assert not _errors(DEFINITION, old)
    assert len(old["rules"]) == 9
