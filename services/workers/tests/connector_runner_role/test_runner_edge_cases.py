"""Runner edge cases from the PRP-117 and PRP-50 follow-ups (#538, #304)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from neurosphere_connector import BindingEnvironment, ConnectorBinding, RunContext, RunResult
from neurosphere_connector.vault import CredentialBroker
from neurosphere_workers.connector_runner import RunnerSettings
from neurosphere_workers.connector_runner.audit import EstateAuditor
from neurosphere_workers.connector_runner.catalog_view import ScopedCatalogView
from neurosphere_workers.connector_runner.context import _apply_binding, _FencedCreate
from neurosphere_workers.connector_runner.lease import LeaseHandle
from neurosphere_workers.connector_runner.sink_edges import RunnerEdgeSink
from neurosphere_workers.connector_runner.tenancy import TenancyGuard

from .connector_runner_support import (
    CUSTOMER,
    DOMAIN,
    World,
    edge_doc,
    grounding_doc,
    make_config,
    make_descriptor,
    run_once,
)

TTL = timedelta(seconds=120)


def _guard(connector_id: str) -> TenancyGuard:
    return TenancyGuard.of(
        customer_id=CUSTOMER, cloud="commercial", connector_id=connector_id, domain_ids=[DOMAIN]
    )


async def _handle(world: World, connector_id: str) -> LeaseHandle:
    lease = await world.leases.acquire(CUSTOMER, connector_id, "me", now=world.clock(), ttl=TTL)
    assert lease is not None
    return LeaseHandle(world.leases, lease, clock=world.clock, ttl=TTL)


async def test_only_the_config_that_wrote_an_edge_ends_it() -> None:
    world = World()
    sinks: dict[str, RunnerEdgeSink] = {}
    for config_id in ("cfg-a", "cfg-b"):
        sinks[config_id] = RunnerEdgeSink(
            repository=world.catalog,
            scopes=world.scopes,
            guard=_guard(config_id),
            handle=await _handle(world, config_id),
            auditor=EstateAuditor(world.audit, world.scopes, CUSTOMER),
            clock=world.clock,
            connector_kind="cursor",
        )
    doc = edge_doc()
    doc["provenance"] = {**doc["provenance"], "source_id": "cfg-a"}
    await sinks["cfg-a"].upsert(doc)
    ended = "2026-12-20T00:00:00Z"
    assert not await sinks["cfg-b"].end_date(edge_id=doc["id"], ended_at=ended)
    assert sinks["cfg-b"].stats.protected == 1
    assert await sinks["cfg-a"].end_date(edge_id=doc["id"], ended_at=ended)


async def test_a_static_status_is_not_written_while_another_replica_holds_the_lease() -> None:
    world = World()
    held = await world.leases.acquire(CUSTOMER, "cfg-a", "other", now=world.clock(), ttl=TTL)
    assert held is not None
    runner = world.runner([make_descriptor(status="not_built")], [make_config()])
    await run_once(runner)
    assert await world.statuses.get(CUSTOMER, "cfg-a") is None


async def test_rotation_hooks_queued_during_a_run_are_drained(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drained: list[CredentialBroker] = []

    async def drain(self: CredentialBroker) -> None:
        drained.append(self)

    monkeypatch.setattr(CredentialBroker, "drain_rotation_hooks", drain)
    seen: list[CredentialBroker] = []

    async def collect(ctx: RunContext) -> RunResult:
        seen.append(ctx.credentials)
        return RunResult()

    runner = World().runner([make_descriptor(collect=collect)], [make_config()])
    await run_once(runner)
    assert seen and drained == seen


async def test_the_catalog_view_hands_out_copies() -> None:
    world = World()
    from neurosphere_core.catalog.repo.documents import parse_entity

    doc = grounding_doc()
    await world.catalog.create_entity(await world.scopes.get(), parse_entity(doc))
    view = ScopedCatalogView(world.catalog, world.scopes, _guard("cfg-a"))
    first = await view.get_entity(doc["id"])
    second = await view.get_entity(doc["id"])
    assert first is not None and second is not None
    assert first == second and first is not second
    listed = await view.list_entities(entity_type="grounding_source")
    assert listed[0] == first and listed[0] is not first


class _Create:
    def __init__(self) -> None:
        self.calls = 0

    async def create(self, **_: Any) -> bool:
        self.calls += 1
        return True


def _env() -> BindingEnvironment:
    return BindingEnvironment(
        catalog=None,  # type: ignore[arg-type]
        clock=World().clock,
        customer_id=CUSTOMER,
        config_id="cfg-a",
        sinks=None,  # type: ignore[arg-type]
    )


async def test_a_binding_create_port_is_type_checked_and_held_to_the_lease() -> None:
    from neurosphere_connector import InventoryPorts
    from neurosphere_core.admin.estate import LeaseLostError

    world = World()
    handle = await _handle(world, "cfg-a")
    own = _Create()
    binding = ConnectorBinding(kind="m365_copilot", inventory=lambda _e: InventoryPorts(create=own))
    create, _ = await _apply_binding(binding, _env(), None, handle)  # type: ignore[arg-type]
    assert isinstance(create, _FencedCreate)
    assert await create.create(entity_kind="agent", natural_key="a", attributes={})
    world.clock.advance(TTL.total_seconds())
    with pytest.raises(LeaseLostError):
        await create.create(entity_kind="agent", natural_key="b", attributes={})
    assert own.calls == 1
    bad = ConnectorBinding(
        kind="m365_copilot",
        inventory=lambda _e: InventoryPorts(create=object()),  # type: ignore[arg-type]
    )
    with pytest.raises(TypeError):
        await _apply_binding(bad, _env(), None, handle)  # type: ignore[arg-type]


async def test_a_hung_rotation_hook_does_not_hold_the_config_for_ever(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def hang(self: CredentialBroker) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(CredentialBroker, "drain_rotation_hooks", hang)
    world = World()
    settings = RunnerSettings(jitter_percent=0, lease_seconds=3)  # one renewal interval is 1 s
    runner = world.runner([make_descriptor()], [make_config()], settings=settings)
    await asyncio.wait_for(run_once(runner), 10)
    assert runner.in_flight == 0
    status = await world.statuses.get(CUSTOMER, "cfg-a")
    assert status is not None and status.state == "healthy"
    failed = [r for r in caplog.records if "rotation hook" in r.getMessage()]
    assert [getattr(r, "reason", None) for r in failed] == ["connector_run_timeout"]


async def test_rotation_hooks_are_skipped_once_the_lease_is_lost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drained: list[CredentialBroker] = []

    async def drain(self: CredentialBroker) -> None:
        drained.append(self)

    monkeypatch.setattr(CredentialBroker, "drain_rotation_hooks", drain)
    world = World()

    async def collect(_ctx: RunContext) -> RunResult:
        world.clock.advance(TTL.total_seconds() + 1)
        return RunResult()

    runner = world.runner([make_descriptor(collect=collect)], [make_config()])
    await run_once(runner)
    assert drained == []
    assert await world.statuses.get(CUSTOMER, "cfg-a") is None
