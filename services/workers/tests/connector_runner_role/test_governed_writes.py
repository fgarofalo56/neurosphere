"""The runner is the guard: a connector cannot write governance decisions (PRP-117 follow-up).

Deny by default: allow-listed entity types on create, allow-listed fields on update, allow-listed
relations and connector-owned edges only. Every refusal is ``forbidden`` with one reason code,
before any audit record and before any store call.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest
from neurosphere_contracts.catalog.v1.edge_override import EdgeOverride
from neurosphere_core.catalog import rules
from neurosphere_core.catalog.repo.documents import parse_edge, parse_entity
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError
from neurosphere_workers.connector_runner import governed
from neurosphere_workers.connector_runner.audit import EstateAuditor
from neurosphere_workers.connector_runner.lease import LeaseHandle
from neurosphere_workers.connector_runner.sink_edges import RunnerEdgeSink, overlay
from neurosphere_workers.connector_runner.sink_entity import RunnerEntityFieldSink
from neurosphere_workers.connector_runner.sink_inventory import RunnerInventorySink
from neurosphere_workers.connector_runner.tenancy import TenancyGuard

from .connector_runner_support import (
    _CATALOG_EXAMPLES,
    CUSTOMER,
    DOMAIN,
    World,
    audit_text,
    edge_doc,
    grounding_doc,
    label,
)

TTL = timedelta(seconds=120)
REASON = "connector_governed_write_refused"
APPROVED = {"state": "approved", "policy_id": None, "policy_version": None}


class Rig:
    def __init__(self, world: World, handle: LeaseHandle) -> None:
        self.world = world
        # A spy over the real store: records every call, still answers.
        self.repo = MagicMock(wraps=world.catalog)
        guard = TenancyGuard.of(
            customer_id=CUSTOMER, cloud="commercial", connector_id="cfg-a", domain_ids=[DOMAIN]
        )
        auditor = EstateAuditor(world.audit, world.scopes, CUSTOMER)
        common: dict[str, Any] = {
            "repository": self.repo,
            "scopes": world.scopes,
            "guard": guard,
            "handle": handle,
            "auditor": auditor,
            "clock": world.clock,
        }
        self.inventory = RunnerInventorySink(**common, connector_kind="cursor", domain_id=DOMAIN)
        self.fields = RunnerEntityFieldSink(**common)
        self.edges = RunnerEdgeSink(**common, connector_kind="cursor")

    async def seed(self, doc: dict[str, Any]) -> None:
        await self.world.catalog.create_entity(await self.world.scopes.get(), parse_entity(doc))

    async def seed_edge(self, doc: dict[str, Any]) -> None:
        await self.world.catalog.put_edge(await self.world.scopes.get(), parse_edge(doc), None)

    async def stored_edge(self, edge_id: str) -> dict[str, Any]:
        edge = await self.world.catalog.get_edge(await self.world.scopes.get(), edge_id)
        assert edge is not None
        return edge.model_dump(mode="json")

    def untouched(self) -> None:
        """No store call and no audit record happened."""
        assert self.repo.method_calls == []
        assert not self.world.audit_store._docs  # type: ignore[attr-defined]


async def _rig() -> Rig:
    world = World()
    lease = await world.leases.acquire(CUSTOMER, "cfg-a", "me", now=world.clock(), ttl=TTL)
    assert lease is not None
    return Rig(world, LeaseHandle(world.leases, lease, clock=world.clock, ttl=TTL))


def _refused(exc: pytest.ExceptionInfo[ForbiddenError]) -> None:
    assert exc.value.reason == REASON
    assert "approval" not in str(exc.value)


# ------------------------------------------------------------------------------- create


@pytest.mark.parametrize("kind", ["agent_version", "policy", "grant", "owner", "domain", "person"])
async def test_create_refuses_types_outside_the_allow_list(kind: str) -> None:
    rig = await _rig()
    attrs = {"agent_id": "x", "version_label": "1", "approval": APPROVED}
    with pytest.raises(ForbiddenError) as exc:
        await rig.inventory.create(entity_kind=kind, natural_key="x", attributes=attrs)
    _refused(exc)
    rig.untouched()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("approval", APPROVED),
        ("classification", "public"),
        ("sensitivity_categories", ["pii"]),
        ("contains_personal_data", False),
        ("owner_id", "someone"),
        ("current_version_id", "commercial:acme:cursor:agent_version:v1"),
        ("Approval", APPROVED),  # case and padding do not help
        (" approval ", APPROVED),
    ],
)
async def test_create_refuses_governed_names_as_field_or_bag_key(name: str, value: object) -> None:
    rig = await _rig()
    attrs = {"display_name": "A", "platform": "other", "source_id": "x", name: value}
    with pytest.raises(ForbiddenError) as exc:
        await rig.inventory.create(entity_kind="agent", natural_key="a", attributes=attrs)
    _refused(exc)
    rig.untouched()


async def test_create_refuses_a_governed_name_nested_in_a_value() -> None:
    rig = await _rig()
    attrs = {"display_name": "A", "platform": "other", "source_id": "x"}
    for nested in ({"note": {"approval": APPROVED}}, {"list": [{"classification": "public"}]}):
        with pytest.raises(ForbiddenError):
            await rig.inventory.create(
                entity_kind="agent", natural_key="a", attributes={**attrs, **nested}
            )
    rig.untouched()


_CREATABLE: dict[str, dict[str, Any]] = {
    "agent": {"display_name": "A", "platform": "other", "source_id": "x"},
    "tool": {"display_name": "T", "source_id": "x"},
    "service": {"display_name": "S", "source_id": "x"},
    "grounding_source": {"display_name": "G", "source_id": "x", "external_labels": [label()]},
    "model_deployment": {"provider": "azure", "model_name": "m", "deployment_name": "d"},
}


@pytest.mark.parametrize("kind", sorted(_CREATABLE))
async def test_allowed_types_can_still_be_created_as_drafts(kind: str) -> None:
    rig = await _rig()
    assert await rig.inventory.create(
        entity_kind=kind, natural_key="k-1", attributes=_CREATABLE[kind]
    )
    stored = await rig.world.catalog.get_entity(
        await rig.world.scopes.get(), f"commercial:{CUSTOMER}:cursor:{kind}:k-1"
    )
    assert stored is not None
    assert stored.lifecycle_status.root == "draft"


async def test_workload_identity_is_allowed_by_name_before_its_model_exists() -> None:
    assert "workload_identity" in governed.CREATABLE_TYPES
    rig = await _rig()
    try:
        await rig.inventory.create(entity_kind="workload_identity", natural_key="w1", attributes={})
    except ForbiddenError:  # pragma: no cover - the assertion below names the failure
        pytest.fail("workload_identity must pass the governed check")
    except InvalidSchemaError:
        pass  # PRP-118 adds the model; until then it is unknown, not refused


# ------------------------------------------------------------------------------- update


async def test_an_approved_agent_version_cannot_be_reached_by_update() -> None:
    rig = await _rig()
    version_id = f"commercial:{CUSTOMER}:cursor:agent_version:v1"
    with pytest.raises(ForbiddenError) as exc:
        await rig.fields.update_fields(entity_id=version_id, fields={"approval": APPROVED})
    _refused(exc)
    rig.untouched()


@pytest.mark.parametrize(
    ("entity", "field", "value"),
    [
        ("agent", "display_name", "x"),
        ("agent", "approval", APPROVED),
        ("agent", "classification", "public"),
        ("agent", "owner_id", "someone"),
        ("agent", "current_version_id", "commercial:acme:cursor:agent_version:v1"),
        ("agent", "lifecycle_status", "active"),
        ("agent", "attributes", {"a": "b"}),
        ("grounding_source", "display_name", "x"),
        ("grounding_source", "classification", "public"),
        ("grounding_source", "sensitivity_categories", ["pii"]),
        ("grounding_source", "contains_personal_data", False),
        ("grounding_source", "owner_id", "someone"),
        ("grounding_source", "enabled", True),
        ("grounding_source", "attributes", {"a": "b"}),
        ("tool", "enabled", True),
        ("policy", "enforcement", "off"),
        ("grant", "enabled", True),
        ("workload_identity", "approval", APPROVED),
        ("workload_identity", "display_name", "x"),
    ],
)
async def test_update_refuses_every_field_outside_the_allow_list(
    entity: str, field: str, value: object
) -> None:
    rig = await _rig()
    with pytest.raises(ForbiddenError) as exc:
        await rig.fields.update_fields(
            entity_id=f"commercial:{CUSTOMER}:cursor:{entity}:k-1", fields={field: value}
        )
    _refused(exc)
    rig.untouched()


async def test_update_refuses_a_governed_name_nested_in_an_allowed_field() -> None:
    rig = await _rig()
    for entity, field in (
        ("workload_identity", "attributes"),
        ("grounding_source", "external_labels"),
    ):
        with pytest.raises(ForbiddenError):
            await rig.fields.update_fields(
                entity_id=f"commercial:{CUSTOMER}:cursor:{entity}:k-1",
                fields={
                    field: [{"classification": "public"}]
                    if field == "external_labels"
                    else {"approval": APPROVED}
                },
            )
    rig.untouched()


async def test_a_mixed_update_is_refused_whole() -> None:
    rig = await _rig()
    doc = grounding_doc()
    await rig.seed(doc)
    rig.repo.reset_mock()
    with pytest.raises(ForbiddenError):
        await rig.fields.update_fields(
            entity_id=doc["id"], fields={"external_labels": [label()], "classification": "public"}
        )
    rig.untouched()


async def test_allowed_update_paths_still_work() -> None:
    rig = await _rig()
    doc = grounding_doc()
    await rig.seed(doc)
    assert await rig.fields.update_fields(
        entity_id=doc["id"], fields={"external_labels": [label("new")]}
    )
    assert (
        governed.check_update(
            f"commercial:{CUSTOMER}:cursor:workload_identity:w",
            {"attributes": {"entitlement": "ok"}},
        )
        == "workload_identity"
    )


# -------------------------------------------------------------------------------- edges


def _example_edge(name: str, **over: Any) -> dict[str, Any]:
    raw = json.loads((_CATALOG_EXAMPLES / name).read_text("utf-8"))
    raw["provenance"] = {
        "method": "import",
        "source_id": "cfg-a",
        "recorded_at": "2026-12-01T08:00:00Z",
    }
    raw.update(over)
    return raw


@pytest.mark.parametrize("example", ["grants_access_to.asserted.json", "owned_by.asserted.json"])
async def test_edges_of_relations_outside_the_allow_list_are_refused(example: str) -> None:
    rig = await _rig()
    with pytest.raises(ForbiddenError) as exc:
        await rig.edges.upsert(_example_edge(example))
    _refused(exc)
    rig.untouched()


async def test_a_curated_or_locked_or_curated_by_steward_edge_is_refused() -> None:
    rig = await _rig()
    curated = _example_edge("depends_on.curated-locked.json")
    assert curated["status"] == "curated"
    locked = edge_doc(lock={"locked": True, "reason": "pin"})
    for doc in (curated, locked):
        with pytest.raises(ForbiddenError) as exc:
            await rig.edges.upsert(doc)
        _refused(exc)
    rig.untouched()


@pytest.mark.parametrize(
    "provenance",
    [
        {"method": "declared", "source_id": "cfg-a"},
        {"method": "steward_curation", "source_id": "cfg-a"},
        {"method": "import", "source_id": "someone-else"},
        {"method": "observed_access", "source_id": "foundry-eastus"},
    ],
)
async def test_edge_provenance_must_be_import_or_access_from_this_config_or_kind(
    provenance: dict[str, str],
) -> None:
    rig = await _rig()
    doc = edge_doc(provenance={**provenance, "recorded_at": "2026-12-01T08:00:00Z"})
    with pytest.raises(ForbiddenError) as exc:
        await rig.edges.upsert(doc)
    _refused(exc)
    rig.untouched()


async def test_connector_edges_with_import_or_observed_access_still_work() -> None:
    rig = await _rig()
    assert await rig.edges.upsert(edge_doc("e-1")) == "created"  # import, this config id
    by_kind = _read_edge("e-2")
    by_kind["provenance"] = {
        "method": "observed_access",
        "source_id": "cursor",  # the connector kind
        "recorded_at": "2026-12-01T08:00:00Z",
    }
    assert await rig.edges.upsert(by_kind) == "created"


def _read_edge(name: str) -> dict[str, Any]:
    raw = _example_edge("reads.asserted.json")
    raw.update(
        id=f"commercial:{CUSTOMER}:neurosphere:reads:{name}",
        source_id=f"commercial:{CUSTOMER}:foundry:agent:a",
        target_id=f"commercial:{CUSTOMER}:foundry:grounding_source:g",
        customer_id=CUSTOMER,
        domain_id=DOMAIN,
        version=1,
        etag="caller-etag",
    )
    return raw


_DECLARED = {
    "method": "declared",
    "source_id": "foundry-eastus",
    "recorded_at": "2026-12-01T08:00:00Z",
}
_OTHER_CONNECTOR = {
    "method": "import",
    "source_id": "cfg-b",
    "recorded_at": "2026-12-01T08:00:00Z",
}


@pytest.mark.parametrize(
    "stored_over",
    [
        {"provenance": _DECLARED},
        {"provenance": _OTHER_CONNECTOR},
        {"status": "curated", "curation": None},
        {"lock": {"locked": True, "reason": "pin"}},
    ],
    ids=["declared", "other-connector", "curated", "locked"],
)
async def test_an_edge_that_is_not_the_connectors_own_is_not_overwritten_or_end_dated(
    stored_over: dict[str, Any],
) -> None:
    rig = await _rig()
    doc = edge_doc(**stored_over)
    await rig.seed_edge(doc)
    before = await rig.stored_edge(doc["id"])
    rig.repo.reset_mock()
    incoming = edge_doc(confidence=0.1, status="inferred", evidence_ids=["ev-9"])
    assert await rig.edges.upsert(incoming) == "protected"
    assert not await rig.edges.end_date(edge_id=doc["id"], ended_at="2026-12-10T00:00:00Z")
    assert rig.edges.stats.protected == 2
    assert await rig.stored_edge(doc["id"]) == before
    assert [c[0] for c in rig.repo.method_calls if c[0] == "put_edge"] == []
    assert not rig.world.audit_store._docs  # type: ignore[attr-defined]


async def test_the_connectors_own_edge_is_updated_and_end_dated() -> None:
    rig = await _rig()
    doc = edge_doc()
    assert await rig.edges.upsert(doc) == "created"
    assert await rig.edges.upsert(edge_doc(confidence=0.5)) == "updated"
    assert await rig.edges.end_date(edge_id=doc["id"], ended_at="2026-12-10T00:00:00Z")
    assert rig.edges.stats.protected == 0


async def test_a_rejected_edge_stays_hidden_when_the_connector_observes_it_again() -> None:
    """Rejects are separate steward documents: the connector only writes the observed edge."""
    rig = await _rig()
    doc = edge_doc()
    await rig.edges.upsert(doc)
    override = json.loads((_CATALOG_EXAMPLES / "edge_override.reject.json").read_text("utf-8"))
    override["edge_id"] = doc["id"]
    reject = EdgeOverride.model_validate(override)
    assert await rig.edges.upsert(edge_doc(confidence=0.4)) == "updated"
    stored = parse_edge(await rig.stored_edge(doc["id"]))
    presented = rules.present_edge(stored, [reject], rig.world.clock())
    assert presented.hidden


def test_attributes_are_merged_never_replaced() -> None:
    stored = {"discovered_from": "entra_identity", "steward_note": "keep", "state": "old"}
    merged = governed.merge_attributes(
        stored, {"state": "complete", "steward_note": None, "discovered_from": "other", "n": 1}
    )
    assert merged == {"discovered_from": "entra_identity", "state": "complete", "n": 1}
    assert stored["state"] == "old"
    assert governed.merge_attributes(None, {"a": "b"}) == {"a": "b"}


def test_overlay_updates_relation_specific_fields_and_keeps_identity_and_evidence() -> None:
    old = edge_doc(security_evidence_ids=[])
    new = {
        **old,
        "entitlements": [{"role_or_permission": "Reader"}],
        "source_id": "elsewhere",
        "created_at": "2030-01-01T00:00:00Z",
        "lock": {"locked": True},
        "evidence_ids": ["ev-new"],
    }
    merged = overlay({**old, "entitlements": []}, new)
    assert merged["entitlements"] == [{"role_or_permission": "Reader"}]
    assert merged["evidence_ids"] == [*old["evidence_ids"], "ev-new"]
    for kept in ("id", "source_id", "created_at", "lock"):
        assert merged.get(kept) == old.get(kept)


async def test_a_re_observation_that_only_moves_the_recorded_time_writes_nothing() -> None:
    rig = await _rig()
    assert await rig.edges.upsert(edge_doc()) == "created"
    audited = len(audit_text(rig.world))
    again = edge_doc()
    again["provenance"] = {**again["provenance"], "recorded_at": "2026-12-09T08:00:00Z"}
    assert await rig.edges.upsert(again) == "unchanged"
    assert len(audit_text(rig.world)) == audited
