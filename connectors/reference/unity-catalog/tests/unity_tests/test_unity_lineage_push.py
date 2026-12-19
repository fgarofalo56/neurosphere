"""UnityLineagePushConnector over a fake transport: dry run, apply, verify, rollback, scoping."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_connector.write import WriteRequest
from neurosphere_connector_unity_catalog.lineage_push import (
    UnityLineagePushConnector,
    lineage_target_id,
    lineage_target_version,
)
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.catalog.v1.lineage_edge_export import LineageEdgeExport
from neurosphere_core.catalog.lineage_export import (
    ObjectRef,
    export_diff,
    export_digest,
    plan_for,
)
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    InvalidSchemaError,
    StaleVersionError,
)

from .unity_fakes import FakeLineage

AGENT = "commercial:acme:foundry:agent:a1"
SOURCE = "commercial:acme:neurosphere:grounding_source:g1"
SINK = "commercial:acme:neurosphere:grounding_source:g2"


def export(*, cloud: str = "commercial", system: str = "unity_catalog") -> LineageEdgeExport:
    def edge(target: str, rel: str, ref: str) -> dict[str, Any]:
        return {
            "source_id": AGENT.replace("commercial", cloud),
            "target_id": target.replace("commercial", cloud),
            "relation_type": rel,
            "external_target_ref": ref,
            "status": "asserted",
            "evidence_ids": [],
        }

    return LineageEdgeExport.model_validate(
        {
            "schema_version": "1.0.0",
            "export_id": "lx-synthetic-a1",
            "cloud": cloud,
            "customer_id": "acme",
            "domain_id": f"{cloud}:acme:neurosphere:domain:d1",
            "target_system": system,
            "edges": [
                edge(SOURCE, "reads", "main.sales.orders"),
                edge(SINK, "writes", "main.sales.summary"),
            ],
            "generated_at": "2026-12-19T09:00:00Z",
        }
    )


def request(doc: LineageEdgeExport | None = None, **over: Any) -> WriteRequest:
    doc = doc or export()
    digest = export_digest(doc)
    values: dict[str, Any] = {
        "target": TargetRef(
            canonical_id=lineage_target_id(doc.cloud.root, doc.customer_id.root, doc.export_id),
            entity_type="unity_lineage",
        ),
        "target_version": lineage_target_version(digest),
        "proposed_diff": export_diff(doc),
    }
    values.update(over)
    return WriteRequest(**values)


async def test_dry_run_names_every_object_and_writes_nothing() -> None:
    api = FakeLineage()
    planned = await UnityLineagePushConnector(api).dry_run(request())
    assert planned.would_change is True
    plan: list[dict[str, Any]] = planned.planned_diff.operations[2].value or []
    kinds = [p["kind"] for p in plan]
    assert kinds == ["external_metadata", "relationship", "relationship"]
    names = {p["name"] for p in plan}
    meta = plan[0]["name"]
    assert meta.startswith("ns_") and "." not in meta
    assert f"main.sales.orders -> {meta}" in names  # reads: table upstream of the agent
    assert f"{meta} -> main.sales.summary" in names  # writes: agent upstream of the table
    assert not any(c.startswith(("create", "delete")) for c in api.calls)
    assert api.objects == set() and api.relationships == set()


async def test_apply_then_verify_matches_exactly() -> None:
    api = FakeLineage()
    connector = UnityLineagePushConnector(api)
    req = request()
    applied = await connector.apply(req)
    assert applied.rollback_token == export().export_id
    assert len(api.objects) == 1 and len(api.relationships) == 2
    verified = await connector.verify(req)
    assert verified.matched is True
    assert verified.observed_state["missing"] == []


async def test_verify_mismatch_on_missing_or_unexpected_relationship() -> None:
    api = FakeLineage()
    connector = UnityLineagePushConnector(api)
    req = request()
    await connector.apply(req)
    meta = next(iter(api.objects))
    api.relationships.add(
        (ObjectRef(kind="external_metadata", name=meta), ObjectRef(kind="table", name="x.y.z"))
    )
    verified = await connector.verify(req)
    assert verified.matched is False
    assert verified.observed_state["unexpected"] == [f"{meta} -> x.y.z"]


async def test_verify_fails_when_the_write_did_not_land() -> None:
    api = FakeLineage(drop_after_create=True)
    connector = UnityLineagePushConnector(api)
    req = request()
    await connector.apply(req)
    assert (await connector.verify(req)).matched is False


async def test_rollback_removes_only_this_exports_objects() -> None:
    foreign_obj = "customer_owned_object"
    foreign_rel = (
        ObjectRef(kind="table", name="main.sales.orders"),
        ObjectRef(kind="external_metadata", name=foreign_obj),
    )
    api = FakeLineage(objects={foreign_obj}, relationships={foreign_rel})
    connector = UnityLineagePushConnector(api)
    req = request()
    applied = await connector.apply(req)
    undone = await connector.rollback(applied)
    assert undone.status == "rolled_back"
    assert api.objects == {foreign_obj}
    assert api.relationships == {foreign_rel}
    assert not any(foreign_obj in c for c in api.calls if c.startswith("delete"))
    again = await connector.rollback(applied)
    assert again.status == "not_needed"


async def test_partial_apply_restores_and_reports_it() -> None:
    api = FakeLineage(fail_on_create=3)
    with pytest.raises(CapabilityUnavailableError) as info:
        await UnityLineagePushConnector(api).apply(request())
    assert info.value.reason == "apply_failed_restored"
    assert api.objects == set() and api.relationships == set()


async def test_partial_apply_with_failed_restore_says_so() -> None:
    api = FakeLineage(fail_on_create=2, fail_deletes=True)
    with pytest.raises(CapabilityUnavailableError) as info:
        await UnityLineagePushConnector(api).apply(request())
    assert info.value.reason == "apply_failed_restore_failed"


async def test_an_export_pushed_before_is_refused_at_dry_run() -> None:
    api = FakeLineage()
    connector = UnityLineagePushConnector(api)
    await connector.apply(request())
    with pytest.raises(StaleVersionError):
        await connector.dry_run(request())


async def test_wrong_target_system_cloud_or_target_is_refused() -> None:
    connector = UnityLineagePushConnector(FakeLineage())
    with pytest.raises(CapabilityUnavailableError):
        await connector.dry_run(request(export(system="purview")))
    with pytest.raises(CapabilityUnavailableError):
        await connector.dry_run(request(export(cloud="government")))
    other = TargetRef(
        canonical_id="commercial:acme:unity_catalog:lineage_export:lx-x",
        entity_type="unity_lineage",
    )
    with pytest.raises(CapabilityUnavailableError):
        await connector.dry_run(request(target=other))
    with pytest.raises(StaleVersionError):
        await connector.dry_run(request(target_version="lineage-export-stale"))


async def test_a_tampered_diff_is_refused() -> None:
    req = request()
    ops = [op.model_copy() for op in req.proposed_diff.operations]
    ops[0] = ops[0].model_copy(update={"value": "0" * 64})
    tampered = req.model_copy(
        update={"proposed_diff": req.proposed_diff.model_copy(update={"operations": ops})}
    )
    with pytest.raises(InvalidSchemaError):
        await UnityLineagePushConnector(FakeLineage()).dry_run(tampered)


def test_government_connector_cannot_be_built() -> None:
    with pytest.raises(ValueError):
        UnityLineagePushConnector(FakeLineage(), cloud="government")


def test_manifest_declares_lineage_push_only() -> None:
    connector = UnityLineagePushConnector(FakeLineage())
    assert connector.manifest.name == "unity-catalog-lineage-push"
    assert connector.advisory is False
    support = connector.manifest.write_support
    assert support is not None and list(support.actions) == ["lineage_push"]


def test_plan_is_empty_for_purview() -> None:
    assert plan_for(export(system="purview")) == ()
