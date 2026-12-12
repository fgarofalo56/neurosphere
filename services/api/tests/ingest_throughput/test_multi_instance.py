"""PRP-84 item 2: two edge processes (``WEB_CONCURRENCY=2``) modelled as two ``create`` calls.

Each instance is a full composition (the real authz and edge builders, a stub data builder, the
ingest service) over SHARED in-memory stores: one admin_config repository (stored settings,
producer records), one fake Cosmos client (the local container bootstrap) and one record of every
published message. Per-process state stays per instance and that is the documented fact: token
buckets, in-flight counters and the producer snapshot are not shared, so effective limits are the
per-process value times the process count (times replicas). No Docker, no emulators, no sleeps.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    FakeClock,
)
from neurosphere_api.ingest import (
    IngestSettings,
    build_service,
    configure_ingest,
)
from neurosphere_api.ingest.auth import StaticProducerRegistry
from neurosphere_api.ingest.producer_store import LayeredProducerRegistry, StoreProducerRegistry
from neurosphere_api.ingest.reasons import ReasonCode
from neurosphere_api.ingest.service import IngestService
from neurosphere_api.runtime import CompositionOverrides
from neurosphere_api.runtime import compose as compose_module
from neurosphere_api.runtime.builders import AUDIT_REPOSITORY, BuildContext, BuilderSpec
from neurosphere_api.runtime.builders import authz as authz_builder
from neurosphere_api.runtime.builders import edge as edge_builder
from neurosphere_core.admin import InMemoryAdminConfigRepository
from neurosphere_core.admin.producers import ProducerAdmin
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.cloud import Settings
from neurosphere_core.payload import HubMessage
from neurosphere_core.stores import CONTAINERS
from runtime_api import runtime_helpers  # pyright: ignore[reportMissingImports]
from runtime_api.runtime_helpers import (  # pyright: ignore[reportMissingImports]
    Composed,
    FakeCosmosClient,
    compose,
    configured_overrides,
    stub_builder,
)

EVENTS = "/api/v1/ingest/events"
CE = {"content-type": "application/cloudevents+json"}
ACTOR = "commercial:contoso:entra:person:p-" + "0c" * 32
SOURCES: Any = {"gw-1": "gateway"}
SETTINGS_KIND = "system_setting"
#: Required components whose real builders need stores this test does not exercise.
REQUIRED_STUBS = (
    "catalog",
    "aggregates",
    "ledger",
    "federation",
    "evaluation",
    "recommendations",
    "review_router",
    "hitl",
    "replay",
    "map",
    "action_plane",
    "reports",
    "mcp_admin",
    "realtime",
)


class CountingRepository(InMemoryAdminConfigRepository):
    """The shared admin_config store; records every list read by kind."""

    def __init__(self) -> None:
        super().__init__(cloud="commercial")
        self.reads: list[str] = []

    async def list_by_kind(self, *args: Any, **kwargs: Any) -> Any:
        self.reads.append(str(args[1]) if len(args) > 1 else "?")
        return await super().list_by_kind(*args, **kwargs)


class TaggedPublisher:
    """One instance's publisher: records into the shared sink, optionally held open."""

    def __init__(self, name: str, sink: list[tuple[str, HubMessage]], *, gated: bool) -> None:
        self.name = name
        self._sink = sink
        self.release = asyncio.Event()
        if not gated:
            self.release.set()
        self.entered = asyncio.Event()

    async def publish(self, messages: Sequence[HubMessage]) -> None:
        self.entered.set()
        await self.release.wait()
        self._sink.extend((self.name, message) for message in messages)


@dataclass
class Instance:
    name: str
    composed: Composed
    publisher: TaggedPublisher
    store: StoreProducerRegistry
    client: httpx.AsyncClient
    secret: str

    @property
    def service(self) -> IngestService:
        return self.composed.app.state.ingest_service

    async def post(self, event_id: str) -> httpx.Response:
        return await self.client.post(
            EVENTS,
            content=json.dumps(_event(event_id)),
            headers={**CE, "Authorization": f"Bearer {PRODUCER}.{self.secret}"},
        )


PRODUCER = "edge-prod"


def _event(event_id: str) -> dict[str, Any]:
    return {
        "specversion": "1.0",
        "id": f"ce-{event_id}",
        "source": "synthetic/producer",
        "type": "com.neurosphere.telemetry.v1",
        "datacontenttype": "application/json",
        "data": {
            "schema_version": "1.0.0",
            "event_id": event_id,
            "event_time": "2026-01-01T00:00:00Z",
            "cloud": "commercial",
            "customer_id": CUSTOMER,
            "source_id": "gw-1",
            "request_id": "req-1",
        },
    }


@dataclass
class World:
    repo: CountingRepository
    cosmos: FakeCosmosClient
    sink: list[tuple[str, HubMessage]]
    secret: str

    def instance(
        self,
        name: str,
        *,
        ingest: IngestSettings | None = None,
        gated: bool = False,
    ) -> Instance:
        clock = FakeClock()
        settings = Settings(env="local")
        publisher = TaggedPublisher(name, self.sink, gated=gated)
        store = StoreProducerRegistry()
        audit = AuditRepository(InMemoryAuditStore())

        def build_data(ctx: BuildContext) -> None:
            ctx.publish(AUDIT_REPOSITORY, audit)
            ctx.ok("audit")

        def build_ingest(ctx: BuildContext) -> None:
            ctx.app.state.ingest_producer_store = store
            registry = LayeredProducerRegistry(store, StaticProducerRegistry([]))
            service = build_service(
                settings, ingest or IngestSettings(), publisher, registry=registry
            )
            configure_ingest(ctx.app, service)

        def build_cosmos(ctx: BuildContext) -> None:
            ctx.cosmos_client()  # makes the composition run its container bootstrap

        chain = (
            authz_builder.BUILDER,
            BuilderSpec("stub-data", ("audit",), build_data),
            BuilderSpec("stub-ingest", (), build_ingest),
            BuilderSpec("stub-cosmos", (), build_cosmos),
            stub_builder("stub-required", REQUIRED_STUBS),
            edge_builder.BUILDER,
        )
        overrides: CompositionOverrides = configured_overrides(
            clock, backends={"admin_config_repository": self.repo}
        )
        composed = compose(overrides, builders=chain, clock=clock, settings=settings)
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=composed.app), base_url="http://edge.test"
        )
        return Instance(name, composed, publisher, store, client, self.secret)


@pytest.fixture(autouse=True)
def _auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime_helpers.configure_auth_env(monkeypatch)


@pytest.fixture
async def world(monkeypatch: pytest.MonkeyPatch) -> World:
    repo = CountingRepository()
    cosmos = FakeCosmosClient()
    monkeypatch.setattr(compose_module, "create_cosmos_client", lambda settings, **kw: cosmos)
    created = await ProducerAdmin(repo, cloud="commercial").create(
        CUSTOMER, PRODUCER, cloud="commercial", sources=SOURCES, updated_by=ACTOR
    )
    assert created.issued is not None
    return World(repo, cosmos, [], created.issued.secret)


@asynccontextmanager
async def running(*instances: Instance) -> AsyncIterator[None]:
    """Start every instance's lifespan at once (gather), stop them all at exit."""
    async with AsyncExitStack() as stack:
        stack.push_async_callback(_close_clients, instances)
        await asyncio.gather(
            *(
                stack.enter_async_context(i.composed.app.router.lifespan_context(i.composed.app))
                for i in instances
            )
        )
        yield


async def _close_clients(instances: Sequence[Instance]) -> None:
    for instance in instances:
        await instance.client.aclose()


async def test_two_instances_start_concurrently_and_idempotently(world: World) -> None:
    first, second = world.instance("a"), world.instance("b")
    # Stored settings: each instance read the shared store once while composing, no error.
    assert world.repo.reads.count(SETTINGS_KIND) == 2

    async with running(first, second):
        for instance in (first, second):
            # Container bootstrap ran per instance and is idempotent over the shared client.
            assert instance.composed.registry.get("cosmos_containers").state == "ok"
            # The refresher's first pass loaded the shared producer record, and did not crash.
            assert instance.store.knows(PRODUCER)
            assert instance.store.last_reason is None
            ready = await instance.client.get("/readyz")
            assert ready.status_code == 200, ready.text
        created = world.cosmos.databases["neurosphere"].containers
        assert sorted(created) == sorted(spec.name for spec in CONTAINERS)  # no duplicates
        assert set(world.cosmos.created_databases) == {"neurosphere"}
        assert len(world.cosmos.created_databases) == 2  # one idempotent create per instance
        assert first.store is not second.store  # the snapshot is per instance


async def test_both_instances_accept_events_concurrently(world: World) -> None:
    first, second = world.instance("a"), world.instance("b")
    count = 12
    async with running(first, second):
        responses = await asyncio.gather(
            *((first if n % 2 == 0 else second).post(f"ev-{n:02d}") for n in range(count))
        )
    assert [r.status_code for r in responses] == [202] * count
    by_instance = {name: [m for who, m in world.sink if who == name] for name in ("a", "b")}
    assert len(by_instance["a"]) == count // 2
    assert len(by_instance["b"]) == count // 2
    assert len(world.sink) == count  # every accepted event was published exactly once


async def test_token_bucket_is_per_instance(world: World) -> None:
    limited = IngestSettings(rate_limit_rps=0.001, rate_limit_burst=2)
    first, second = world.instance("a", ingest=limited), world.instance("b", ingest=limited)
    async with running(first, second):
        a = [(await first.post(f"a-{n}")).status_code for n in range(3)]
        assert a == [202, 202, 429]  # instance a's bucket (burst 2) is empty
        refused = await first.post("a-3")
        assert refused.json()["reason"] == ReasonCode.RATE_LIMITED
        # b has its own full bucket: effective burst is 2 x processes (and x replicas).
        b = [(await second.post(f"b-{n}")).status_code for n in range(3)]
        assert b == [202, 202, 429]


async def test_in_flight_counter_is_per_instance(world: World) -> None:
    capped = IngestSettings(max_in_flight=1)
    first = world.instance("a", ingest=capped, gated=True)
    second = world.instance("b", ingest=capped, gated=True)
    async with running(first, second):
        held_a = asyncio.create_task(first.post("a-held"))
        await first.publisher.entered.wait()
        assert first.service.in_flight == 1
        assert second.service.in_flight == 0  # not shared

        refused = await first.post("a-refused")  # a is full: refused at once
        assert refused.status_code == 429
        assert refused.json()["reason"] == ReasonCode.INGEST_OVERLOADED
        assert (first.service.overloaded, second.service.overloaded) == (1, 0)

        held_b = asyncio.create_task(second.post("b-held"))  # b still admits its own request
        await second.publisher.entered.wait()
        assert (first.service.in_flight, second.service.in_flight) == (1, 1)  # cap x processes

        first.publisher.release.set()
        second.publisher.release.set()
        assert [r.status_code for r in await asyncio.gather(held_a, held_b)] == [202, 202]
    assert (first.service.in_flight, second.service.in_flight) == (0, 0)
    assert sorted(who for who, _ in world.sink) == [
        "a",
        "b",
    ]  # the refused request published nothing
