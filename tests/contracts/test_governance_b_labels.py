"""Labels and lineage contracts (PRP-110 item 2).

ExternalLabel, GroundingSource.external_labels, LabelMapping (body of admin_kind
label_mapping), LineageEdgeExport and the lineage_push action kind. ``uniqueItems`` is dropped
by the generated Pydantic model (ADR-0004), so it is pinned inline against the JSON Schema.
Nothing here diffs against the v1 baseline snapshot.
"""

from __future__ import annotations

import copy
from typing import Any, get_args

import pytest
from contract_support import SCHEMA_ROOT, load_json, load_schema, model_for, schema_errors
from neurosphere_connector.manifest import WriteAction
from pydantic import ValidationError

COMMON = "catalog/v1/common.schema.json"
GROUNDING = "catalog/v1/grounding_source.schema.json"
MAPPING = "catalog/v1/label_mapping.schema.json"
EXPORT = "catalog/v1/lineage_edge_export.schema.json"
ADMIN_COMMON = "admin/v1/common.schema.json"
DOCUMENT = "admin/v1/admin-config-document.schema.json"
MANIFEST = "connectors/v1/connector-manifest.schema.json"
EXAMPLES = SCHEMA_ROOT / "catalog" / "v1" / "examples"


def _ex(rel: str) -> dict[str, Any]:
    return copy.deepcopy(load_json(EXAMPLES / rel))


def _source() -> dict[str, Any]:
    return _ex("valid/grounding_source.external-labels.json")


def _mapping() -> dict[str, Any]:
    return _ex("valid/label_mapping.purview-finance.json")


def _export() -> dict[str, Any]:
    return _ex("valid/lineage_edge_export.purview.json")


def _errors(rel: str, doc: Any) -> list[Any]:
    return list(schema_errors(rel, doc))


# ------------------------------------------------------------------ ExternalLabel


def test_grounding_source_with_labels_validates() -> None:
    doc = _source()
    assert len(doc["external_labels"]) == 2
    assert not _errors(GROUNDING, doc)
    model_for(GROUNDING).model_validate(doc)


def test_grounding_source_without_labels_still_validates_and_defaults_to_empty() -> None:
    doc = _ex("valid/grounding_source.minimal-and-typical.json")
    assert "external_labels" not in doc
    assert not _errors(GROUNDING, doc)
    assert model_for(GROUNDING).model_validate(doc).external_labels == []


def test_external_labels_are_capped_at_32() -> None:
    doc = _source()
    label = doc["external_labels"][0]
    doc["external_labels"] = [copy.deepcopy(label) for _ in range(32)]
    assert not _errors(GROUNDING, doc)
    doc["external_labels"].append(copy.deepcopy(label))
    assert _errors(GROUNDING, doc)
    with pytest.raises(ValidationError):
        model_for(GROUNDING).model_validate(doc)


def _label_defs() -> dict[str, Any]:
    return load_schema(COMMON)["$defs"]["external_label"]


def test_external_label_title_and_precedence_rule_are_recorded() -> None:
    node = _label_defs()
    assert node["title"] == "ExternalLabel"
    text = node["description"].lower()
    assert "steward-curated" in text
    assert "customer label" in text
    assert "inference" in text
    assert (
        "open-ended: readers must tolerate unknown values"
        in node["properties"]["system"]["description"].lower()
    )


@pytest.mark.parametrize("system", ["Purview", "unknown system!", "", "x" * 40])
def test_external_label_rejects_an_unknown_system_key(system: str) -> None:
    doc = _source()
    doc["external_labels"][0]["system"] = system
    assert _errors(GROUNDING, doc)
    with pytest.raises(ValidationError):
        model_for(GROUNDING).model_validate(doc)


@pytest.mark.parametrize("field", ["label_name", "label_id"])
def test_external_label_bounds(field: str) -> None:
    doc = _source()
    doc["external_labels"][0][field] = "x" * 256
    assert not _errors(GROUNDING, doc)
    doc["external_labels"][0][field] = "x" * 257
    assert _errors(GROUNDING, doc)
    doc["external_labels"][0][field] = ""
    assert _errors(GROUNDING, doc)


def test_external_label_rejects_an_unknown_member_and_a_bad_kind() -> None:
    doc = _source()
    doc["external_labels"][0]["asset_content"] = "x"
    assert _errors(GROUNDING, doc)
    doc = _source()
    doc["external_labels"][0]["label_kind"] = "owner"
    assert _errors(GROUNDING, doc)


# ------------------------------------------------------------------ LabelMapping


def test_label_mapping_validates() -> None:
    doc = _mapping()
    assert not _errors(MAPPING, doc)
    model_for(MAPPING).model_validate(doc)


def test_label_mapping_description_records_the_precedence_rule() -> None:
    text = load_schema(MAPPING)["description"].lower()
    assert "steward-curated" in text and "customer label" in text and "inference" in text


def test_label_mapping_rejects_an_unknown_sensitivity_category() -> None:
    doc = _mapping()
    doc["entries"][0]["sensitivity_categories"] = ["secret_sauce"]
    assert _errors(MAPPING, doc)
    with pytest.raises(ValidationError):
        model_for(MAPPING).model_validate(doc)


def test_label_mapping_entry_bounds() -> None:
    doc = _mapping()
    doc["entries"][0]["sensitivity_categories"] = []
    assert _errors(MAPPING, doc)
    doc["entries"][0]["sensitivity_categories"] = ["pii", "pii"]  # uniqueItems: JSON Schema only
    assert _errors(MAPPING, doc)
    doc = _mapping()
    doc["entries"][0]["classification"] = "top_secret"
    assert _errors(MAPPING, doc)
    doc = _mapping()
    del doc["entries"][1]["classification"]
    assert not _errors(MAPPING, doc)
    assert model_for(MAPPING).model_validate(doc).entries[1].classification is None


def test_label_mapping_caps_entries_at_512() -> None:
    doc = _mapping()
    entry = doc["entries"][0]
    doc["entries"] = [copy.deepcopy(entry) for _ in range(512)]
    assert not _errors(MAPPING, doc)
    doc["entries"].append(copy.deepcopy(entry))
    assert _errors(MAPPING, doc)


@pytest.mark.parametrize("system", ["purview", "unity_catalog", "manual"])
def test_label_mapping_systems(system: str) -> None:
    doc = _mapping()
    doc["system"] = system
    assert not _errors(MAPPING, doc)
    doc["system"] = "collibra"
    assert _errors(MAPPING, doc)


def test_label_mapping_requires_scope_members_and_a_slug_id() -> None:
    for key in ("customer_id", "domain_id", "cloud", "version", "entries"):
        doc = _mapping()
        del doc[key]
        assert _errors(MAPPING, doc), key
    doc = _mapping()
    doc["mapping_id"] = "Not A Slug"
    assert _errors(MAPPING, doc)
    doc = _mapping()
    doc["version"] = 0
    assert _errors(MAPPING, doc)


# ------------------------------------------------------------------ admin_kind label_mapping


def _envelope(body: dict[str, Any], kind: str = "label_mapping") -> dict[str, Any]:
    base = load_json(
        SCHEMA_ROOT / "admin" / "v1" / "examples" / "valid" / "admin-config-document.domain.json"
    )
    return {**copy.deepcopy(base), "kind": kind, "id": "purview-finance", "body": body}


def test_admin_kind_gains_label_mapping_and_stays_open_ended() -> None:
    kind = load_schema(ADMIN_COMMON)["$defs"]["admin_kind"]
    assert kind["enum"][-1] == "label_mapping"
    assert "open-ended: readers must tolerate unknown values" in kind["description"].lower()


def test_label_mapping_kind_pins_its_body() -> None:
    assert not _errors(DOCUMENT, _envelope(_mapping()))
    model_for(DOCUMENT).model_validate(_envelope(_mapping()))
    domain_body = _envelope({})["body"]
    assert _errors(DOCUMENT, _envelope(domain_body))
    # The body is rejected under every other kind.
    for other in ("domain", "system_setting", "budget", "enforcement_binding"):
        assert _errors(DOCUMENT, _envelope(_mapping(), kind=other)), other


# ------------------------------------------------------------------ LineageEdgeExport


def test_lineage_edge_export_validates() -> None:
    doc = _export()
    assert not _errors(EXPORT, doc)
    model_for(EXPORT).model_validate(doc)


def test_lineage_edge_export_caps_edges_at_500() -> None:
    doc = _export()
    edge = doc["edges"][0]
    doc["edges"] = [copy.deepcopy(edge) for _ in range(500)]
    assert not _errors(EXPORT, doc)
    doc["edges"].append(copy.deepcopy(edge))
    assert _errors(EXPORT, doc)
    with pytest.raises(ValidationError):
        model_for(EXPORT).model_validate(doc)
    doc["edges"] = []
    assert _errors(EXPORT, doc)


@pytest.mark.parametrize("relation", ["invokes", "grounded_by", "READS", ""])
def test_lineage_edge_export_relation_is_reads_or_writes(relation: str) -> None:
    doc = _export()
    doc["edges"][0]["relation_type"] = relation
    assert _errors(EXPORT, doc)
    with pytest.raises(ValidationError):
        model_for(EXPORT).model_validate(doc)


def test_lineage_edge_export_endpoints_and_target_system() -> None:
    doc = _export()
    doc["edges"][0]["source_id"] = "commercial:contoso:foundry:tool:x"
    assert _errors(EXPORT, doc)
    doc = _export()
    doc["edges"][0]["target_id"] = "commercial:contoso:foundry:service:x"
    assert _errors(EXPORT, doc)
    doc = _export()
    doc["target_system"] = "collibra"
    assert _errors(EXPORT, doc)
    doc = _export()
    doc["edges"][0]["evidence_ids"] = [f"trace-{n}" for n in range(21)]
    assert _errors(EXPORT, doc)
    doc = _export()
    doc["edges"][0]["external_target_ref"] = "x" * 1025
    assert _errors(EXPORT, doc)


# ------------------------------------------------------------------ lineage_push action kind


def test_connector_manifest_and_sdk_gain_lineage_push_only() -> None:
    actions = load_schema(MANIFEST)["$defs"]["write_support"]["properties"]["actions"]
    schema_enum = actions["items"]["enum"]
    assert schema_enum[-1] == "lineage_push"
    assert "ticket_create" not in schema_enum  # belongs to a later item
    assert list(get_args(WriteAction)) == schema_enum
