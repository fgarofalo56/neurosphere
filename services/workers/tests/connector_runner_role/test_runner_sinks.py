"""Runner-built sinks: usage, create-only inventory, field updates, edges and events."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Any

import pytest
from neurosphere_contracts.estate.v1.usage_report import UsageReport
from neurosphere_core.catalog.repo.documents import parse_edge, parse_entity
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError, StaleVersionError
from neurosphere_workers.connector_runner.audit import EstateAuditor
from neurosphere_workers.connector_runner.lease import LeaseHandle
from neurosphere_workers.connector_runner.sink_edges import RunnerEdgeSink
from neurosphere_workers.connector_runner.sink_entity import RunnerEntityFieldSink
from neurosphere_workers.connector_runner.sink_events import RunnerEventSink
from neurosphere_workers.connector_runner.sink_inventory import RunnerInventorySink
from neurosphere_workers.connector_runner.sink_usage import RunnerUsageSink, validate_usage_report
from neurosphere_workers.connector_runner.tenancy import TenancyGuard

from .connector_runner_support import (
    CUSTOMER,
    DOMAIN,
    OTHER_DOMAIN,
    World,
    agent_doc,
    audit_text,
    edge_doc,
    grounding_doc,
    label,
)

TTL = timedelta(seconds=120)


def _report(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema_version": "1.0.0",
        "report_id": "r-1",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "domain_id": DOMAIN,
        "source_system": "cursor",
        "connector_id": "cfg-a",
        "period_start": "2026-12-01T00:00:00Z",
        "period_end": "2026-12-02T00:00:00Z",
        "granularity": "day",
        "metrics": [{"metric": "seats_active", "value": 3.0, "unit": "count"}],
        "per_user_available": False,
        "collected_at": "2026-12-02T01:00:00Z",
    }
    base.update(over)
    return base


def _metric(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"metric": "seats_active", "value": 3.0, "unit": "count"}
    base.update(over)
    return base


class Rig:
    def __init__(self, world: World, handle: LeaseHandle) -> None:
        self.world = world
        self.handle = handle
        self.guard = TenancyGuard.of(
            customer_id=CUSTOMER, cloud="commercial", connector_id="cfg-a", domain_ids=[DOMAIN]
        )
        self.auditor = EstateAuditor(world.audit, world.scopes, CUSTOMER)

    def usage(self) -> RunnerUsageSink:
        return RunnerUsageSink(
            repository=self.world.usage,
            guard=self.guard,
            handle=self.handle,
            auditor=self.auditor,
            connector_kind="cursor",
        )

    def inventory(self) -> RunnerInventorySink:
        return RunnerInventorySink(
            repository=self.world.catalog,
            scopes=self.world.scopes,
            guard=self.guard,
            handle=self.handle,
            auditor=self.auditor,
            connector_kind="cursor",
            domain_id=DOMAIN,
            clock=self.world.clock,
        )

    def fields(self) -> RunnerEntityFieldSink:
        return RunnerEntityFieldSink(
            repository=self.world.catalog,
            scopes=self.world.scopes,
            guard=self.guard,
            handle=self.handle,
            auditor=self.auditor,
            clock=self.world.clock,
        )

    def edges(self) -> RunnerEdgeSink:
        return RunnerEdgeSink(
            repository=self.world.catalog,
            scopes=self.world.scopes,
            guard=self.guard,
            handle=self.handle,
            auditor=self.auditor,
            clock=self.world.clock,
        )

    async def seed(self, doc: dict[str, Any]) -> None:
        await self.world.catalog.create_entity(await self.world.scopes.get(), parse_entity(doc))


async def _rig() -> Rig:
    world = World()
    lease = await world.leases.acquire(CUSTOMER, "cfg-a", "me", now=world.clock(), ttl=TTL)
    assert lease is not None
    return Rig(world, LeaseHandle(world.leases, lease, clock=world.clock, ttl=TTL))


# ------------------------------------------------------------------------------------ usage


async def test_usage_report_is_stored_and_audited() -> None:
    rig = await _rig()
    await rig.usage().emit(UsageReport.model_validate(_report()))
    assert await rig.world.usage.get(CUSTOMER, "r-1") is not None
    assert "estate.usage_report.put" in audit_text(rig.world)


@pytest.mark.parametrize(
    "over",
    [
        {"customer_id": "other"},
        {"cloud": "government", "domain_id": "government:acme:neurosphere:domain:d1"},
        {"domain_id": OTHER_DOMAIN},
        {"connector_id": "someone-else"},
    ],
)
async def test_report_for_another_customer_cloud_domain_or_connector_is_refused(
    over: dict[str, Any],
) -> None:
    rig = await _rig()
    with pytest.raises(ForbiddenError):
        await rig.usage().emit(UsageReport.model_validate(_report(**over)))
    assert list(await rig.world.usage.list(CUSTOMER)) == []
    assert list(await rig.world.usage.list("other")) == []


@pytest.mark.parametrize(
    "over",
    [
        {"metrics": [_metric(metric="cost", unit="count")]},
        {"metrics": [_metric(metric="tokens", unit="count")]},
        {"metrics": [_metric(), _metric(value=4.0)]},  # (metric, feature) twice
        {"metrics": [_metric(unit="count", currency="USD")]},
        {"metrics": [_metric(unit="currency", metric="cost", value=1.0)]},  # no currency
        {"metrics": [_metric(value=2.0, suppressed_below=5)]},
        {"period_end": "2026-11-30T00:00:00Z"},
        {"cloud": "government"},  # domain prefix is commercial
    ],
)
def test_rules_the_generated_model_drops_are_enforced(over: dict[str, Any]) -> None:
    with pytest.raises(InvalidSchemaError):
        validate_usage_report(UsageReport.model_validate(_report(**over)))


def test_same_metric_with_different_features_is_unique() -> None:
    metrics = [_metric(feature="chat"), _metric(feature="agent")]
    validate_usage_report(UsageReport.model_validate(_report(metrics=metrics)))


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_a_model_construct_bypass_is_revalidated() -> None:
    bad = UsageReport.model_construct(**{**_report(), "granularity": "fortnight"})
    with pytest.raises(InvalidSchemaError):
        validate_usage_report(bad)


# ------------------------------------------------------------------------------- inventory


def _agent_attrs(**over: Any) -> dict[str, Any]:
    base = {
        "display_name": "Found",
        "agent_kind": "assistant",
        "platform": "other",
        "source_id": "x",
    }
    base.update(over)
    return base


async def test_inventory_creates_drafts_and_never_overwrites() -> None:
    rig = await _rig()
    sink = rig.inventory()
    assert await sink.create(entity_kind="agent", natural_key="Bot-1", attributes=_agent_attrs())
    assert not await sink.create(
        entity_kind="agent", natural_key="bot-1", attributes=_agent_attrs(display_name="Changed")
    )
    entity = await rig.world.catalog.get_entity(
        await rig.world.scopes.get(), f"commercial:{CUSTOMER}:cursor:agent:bot-1"
    )
    assert entity is not None
    assert entity.display_name.root == "Found"  # type: ignore[union-attr]
    assert entity.lifecycle_status.root == "draft"  # type: ignore[union-attr]
    assert (sink.stats.created, sink.stats.existing, sink.stats.collisions) == (1, 1, 0)
    assert "estate.inventory.create" in audit_text(rig.world)


async def test_an_existing_curated_entity_is_a_counted_collision_and_untouched() -> None:
    rig = await _rig()
    await rig.seed(
        agent_doc(name="bot-2").copy() | {"id": f"commercial:{CUSTOMER}:cursor:agent:bot-2"}
    )
    sink = rig.inventory()
    assert not await sink.create(
        entity_kind="agent", natural_key="bot-2", attributes=_agent_attrs(display_name="Hijack")
    )
    assert sink.stats.collisions == 1
    kept = await rig.world.catalog.get_entity(
        await rig.world.scopes.get(), f"commercial:{CUSTOMER}:cursor:agent:bot-2"
    )
    assert kept is not None and kept.display_name.root == "Support bot"  # type: ignore[union-attr]


async def test_inventory_refuses_protected_attributes_bad_keys_and_foreign_domains() -> None:
    rig = await _rig()
    sink = rig.inventory()
    for attrs in (_agent_attrs(domain_id=OTHER_DOMAIN), _agent_attrs(lifecycle_status="active")):
        with pytest.raises(InvalidSchemaError):
            await sink.create(entity_kind="agent", natural_key="x", attributes=attrs)
    with pytest.raises(InvalidSchemaError):
        await sink.create(entity_kind="agent", natural_key="Bad Key!", attributes=_agent_attrs())
    with pytest.raises(ForbiddenError):
        await sink.create(entity_kind="nonsense", natural_key="x", attributes={})
    with pytest.raises(ForbiddenError):
        RunnerInventorySink(
            repository=rig.world.catalog,
            scopes=rig.world.scopes,
            guard=rig.guard,
            handle=rig.handle,
            auditor=rig.auditor,
            connector_kind="cursor",
            domain_id=OTHER_DOMAIN,
            clock=rig.world.clock,
        )


# ----------------------------------------------------------------------------- field sink


async def test_update_fields_sets_named_fields_on_an_existing_entity_only() -> None:
    rig = await _rig()
    doc = grounding_doc()
    await rig.seed(doc)
    sink = rig.fields()
    labels = {"external_labels": [label("a")]}
    assert await sink.update_fields(entity_id=doc["id"], fields=labels)
    assert not await sink.update_fields(entity_id=doc["id"], fields=labels)
    ghost_id = f"commercial:{CUSTOMER}:foundry:grounding_source:ghost"
    assert not await sink.update_fields(entity_id=ghost_id, fields=labels)
    ghost = await rig.world.catalog.get_entity(await rig.world.scopes.get(), ghost_id)
    assert ghost is None  # never creates
    assert "estate.entity.update_fields" in audit_text(rig.world)


@pytest.mark.parametrize("field", ["id", "etag", "version", "domain_id", "customer_id", "cloud"])
async def test_update_fields_refuses_protected_fields(field: str) -> None:
    rig = await _rig()
    doc = grounding_doc()
    await rig.seed(doc)
    with pytest.raises(ForbiddenError):
        await rig.fields().update_fields(entity_id=doc["id"], fields={field: "x"})


async def test_update_fields_is_tenancy_and_etag_checked() -> None:
    rig = await _rig()
    foreign = grounding_doc(name="foreign", domain=OTHER_DOMAIN)
    mine = grounding_doc()
    await rig.seed(foreign)
    await rig.seed(mine)
    sink = rig.fields()
    labels = {"external_labels": [label("a")]}
    with pytest.raises(ForbiddenError):
        await sink.update_fields(entity_id=foreign["id"], fields=labels)
    with pytest.raises(StaleVersionError):
        await sink.update_fields(entity_id=mine["id"], fields=labels, expected_etag="not-the-etag")
    with pytest.raises(InvalidSchemaError):  # revalidated against the entity model
        await sink.update_fields(entity_id=mine["id"], fields={"external_labels": [{"x": 1}]})


# -------------------------------------------------------------------------------- edges


async def test_edge_upsert_created_unchanged_updated_and_evidence_is_append_only() -> None:
    rig = await _rig()
    sink = rig.edges()
    doc = edge_doc(evidence_ids=["ev-1"])
    assert await sink.upsert(doc) == "created"
    assert await sink.upsert(doc) == "unchanged"
    changed = edge_doc(confidence=0.5, evidence_ids=["ev-2"])
    assert await sink.upsert(changed) == "updated"
    stored = await rig.world.catalog.get_edge(await rig.world.scopes.get(), doc["id"])
    assert stored is not None
    assert [e.root for e in stored.evidence_ids] == ["ev-1", "ev-2"]  # type: ignore[attr-defined]
    assert "estate.edge.upsert" in audit_text(rig.world)


async def test_edges_outside_the_config_tenancy_are_refused() -> None:
    rig = await _rig()
    sink = rig.edges()
    with pytest.raises(ForbiddenError):
        await sink.upsert(edge_doc(domain=OTHER_DOMAIN))
    with pytest.raises(ForbiddenError):
        await sink.upsert(edge_doc(source_id="commercial:other:foundry:service:src"))
    with pytest.raises(InvalidSchemaError):
        await sink.upsert({"id": "nope"})
    with pytest.raises(ForbiddenError):
        await sink.end_date(edge_id="commercial:other:neurosphere:depends_on:e-1", ended_at="x")


async def test_edge_end_date_once() -> None:
    rig = await _rig()
    sink = rig.edges()
    doc = edge_doc()
    await sink.upsert(doc)
    with pytest.raises(InvalidSchemaError):
        await sink.end_date(edge_id=doc["id"], ended_at="2020-01-01T00:00:00Z")  # before valid_from
    assert await sink.end_date(edge_id=doc["id"], ended_at="2026-12-01T00:00:00Z")
    assert not await sink.end_date(edge_id=doc["id"], ended_at="2026-12-02T00:00:00Z")
    assert not await sink.end_date(
        edge_id=f"commercial:{CUSTOMER}:neurosphere:depends_on:ghost",
        ended_at="2026-12-01T00:00:00Z",
    )
    stored = await rig.world.catalog.get_edge(await rig.world.scopes.get(), doc["id"])
    assert stored is not None and stored.validity.valid_to is not None
    assert parse_edge(stored.model_dump(mode="json")) is not None


# ------------------------------------------------------------------------------- events


class _Poster:
    def __init__(self) -> None:
        self.batches: list[Sequence[Mapping[str, Any]]] = []

    async def post(self, events: Sequence[Mapping[str, Any]]) -> int:
        self.batches.append(events)
        return len(events)


def _event(n: int = 1, **over: Any) -> dict[str, Any]:
    base = {
        "schema_version": "1.0.0",
        "event_id": f"evt-{n}",
        "event_time": "2026-12-10T12:00:00Z",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "source_id": "cursor-1",
    }
    base.update(over)
    return base


async def test_events_are_validated_tenancy_checked_and_posted_in_batches() -> None:
    rig = await _rig()
    poster = _Poster()
    sink = RunnerEventSink(
        poster=poster, guard=rig.guard, handle=rig.handle, connector_kind="cursor"
    )
    for n in range(150):
        await sink.emit(_event(n))
    with pytest.raises(ForbiddenError):
        await sink.emit(_event(customer_id="other"))
    with pytest.raises(ForbiddenError):
        await sink.emit(_event(domain_id=OTHER_DOMAIN))
    with pytest.raises(InvalidSchemaError):
        await sink.emit({"event_id": "x"})
    with pytest.raises(InvalidSchemaError):
        await sink.emit(
            _event(
                payload_ref={
                    "pointer": "p",
                    "redaction_state": "pending",
                    "content_parts": [],
                }
            )
        )
    await sink.flush()
    assert [len(b) for b in poster.batches] == [100, 50]
    assert poster.batches[0][0]["type"].startswith("com.neurosphere")
    assert sink.posted == 150


async def test_events_are_not_posted_after_the_lease_is_lost() -> None:
    rig = await _rig()
    poster = _Poster()
    sink = RunnerEventSink(
        poster=poster, guard=rig.guard, handle=rig.handle, connector_kind="cursor"
    )
    await sink.emit(_event())
    rig.world.clock.advance(500)
    with pytest.raises(Exception, match="Stale"):
        await sink.flush()
    assert poster.batches == []
