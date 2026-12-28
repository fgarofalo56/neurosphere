"""The ingestion, projections and aggregates roles built by the real worker builders on
``NS_PLATFORM=kubernetes``: PostgreSQL stores from the installed adapter, the in-memory event
stream and object store, and no Azure client anywhere. Their ledger totals, outbox contents and
aggregate documents equal those of the same batch over the in-memory stores, also when the
ingestion role dies mid-batch and is started again. The lifecycle targets delete on PostgreSQL;
the lifecycle role itself still refuses (its job stores are PRP-91).
"""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import azure.cosmos
import azure.cosmos.aio
import azure.identity
import azure.identity.aio
import azure.storage.blob.aio
import neurosphere_core.platform.registry as registry_module
import pytest
from dp_support import HERE, load
from neurosphere_adapters_postgres import registration as postgres_registration
from neurosphere_adapters_postgres.collection import PgCollection, PgQuery
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.schema import apply_migrations
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_core.aggregates.store import InMemoryAggregateStore
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.cloud import Settings
from neurosphere_core.eventstream import InMemoryEventStream
from neurosphere_core.ledger import CostLedger, PriceTable
from neurosphere_core.ledger.service import StoreLedgerReader
from neurosphere_core.ledger.store import InMemoryLedgerStore
from neurosphere_core.ledger.totals import TimeWindow
from neurosphere_core.objectstore import InMemoryObjectStore
from neurosphere_core.platform import DeploymentTarget
from neurosphere_workers.aggregates.handler import AggregateProjection
from neurosphere_workers.aggregates.sources import StoreLedgerSource
from neurosphere_workers.archive.settings import ArchiveSettings, resolve_pseudonym_key
from neurosphere_workers.archive.sink import BlobArchiveSink
from neurosphere_workers.ingestion.consumer import IngestionConsumer
from neurosphere_workers.ingestion.fakes import FakeMarkerStore, FakeWatermarkStore
from neurosphere_workers.ingestion.pipeline import PipelineDeps
from neurosphere_workers.ingestion.settings import IngestionSettings
from neurosphere_workers.postgres_stores.outbox import PgCheckpointStore, PgOutboxStore
from neurosphere_workers.projections.outbox import (
    SINK_AGGREGATES,
    SINK_CATALOG,
    CostLedgerSink,
    InMemoryCheckpointStore,
    InMemoryOutboxStore,
    OutboxReader,
    OutboxWriter,
)
from neurosphere_workers.quarantine import BlobQuarantineSink
from neurosphere_workers.runtime import factories
from neurosphere_workers.runtime.archive_reader import ArchiveReader, ArchiveTraceEventSource
from neurosphere_workers.runtime.roles import RoleConfigError
from neurosphere_workers.runtime.settings import AuthSettings, StoreSettings, WorkerSettings

pytestmark = pytest.mark.portable
BackendContext = registry_module.BackendContext
BackendRegistry = registry_module.BackendRegistry
PortName = registry_module.PortName

support: Any = load(
    "dp_ingestion_support",
    HERE.parents[2] / "services" / "workers" / "tests" / "ingestion" / "support.py",
)
WINDOW = TimeWindow(datetime(2020, 1, 1, tzinfo=UTC), datetime(2035, 1, 1, tzinfo=UTC))
EVENTS_PER_KIND = 20


class _Objects(InMemoryObjectStore):
    """Fails one write, to kill the role in the middle of a batch."""

    def __init__(self) -> None:
        super().__init__()
        self.fail_after: int | None = None
        self.writes = 0

    async def put_if_absent(self, *args: Any, **kwargs: Any) -> Any:
        self.writes += 1
        if self.fail_after is not None and self.writes > self.fail_after:
            self.fail_after = None
            raise RuntimeError("the archive went away")
        return await super().put_if_absent(*args, **kwargs)


class _Entry:
    def __init__(self, name: str, register: Callable[[BackendRegistry], None]) -> None:
        self.name = name
        self._register = register

    def load(self) -> Callable[[BackendRegistry], None]:
        return self._register


def _in_memory_transport(
    stream: InMemoryEventStream, objects: dict[str, _Objects]
) -> Callable[[BackendRegistry], None]:
    def register(registry: BackendRegistry) -> None:
        def consumer(ctx: BackendContext) -> object:
            return stream.consumer("normalizer")

        def store(ctx: BackendContext) -> object:
            purpose = getattr(ctx, "options")["purpose"]  # noqa: B009 - a worker context
            return objects["quarantine" if purpose == "quarantine" else "archive"]

        registry.register(DeploymentTarget.KUBERNETES, PortName.event_consumer, consumer)
        registry.register(DeploymentTarget.KUBERNETES, PortName.object_store, store)

    return register


def _batch() -> tuple[str, list[bytes]]:
    """One customer's telemetry and cost messages, with a duplicate, a late event and junk."""
    telemetry, cost = support.sandbox_bundle()
    customer = Counter(d["customer_id"] for d in telemetry).most_common(1)[0][0]
    mine = [d for d in telemetry if d["customer_id"] == customer][:EVENTS_PER_KIND]
    bills = [d for d in cost if d["customer_id"] == customer][:EVENTS_PER_KIND]
    bodies = [support.hub_message(d).to_bytes() for d in mine]
    bodies += [support.hub_message(d, "cost").to_bytes() for d in bills]
    late = support.telemetry_at(mine[0], "evt-late", datetime(2026, 9, 1, tzinfo=UTC))
    bodies += [bodies[0], support.hub_message(late).to_bytes(), b"{not json"]
    return customer, bodies


def _publish(stream: InMemoryEventStream, bodies: list[bytes]) -> None:
    for body in bodies:
        stream.publish("0", body)


async def _until(done: Callable[[], Any], what: str, seconds: float = 60.0) -> None:
    async with asyncio.timeout(seconds):
        while not await done():  # noqa: ASYNC110 - the state is in another component
            await asyncio.sleep(0.25)


async def _run_until(role: Any, done: Callable[[], Any], what: str) -> None:
    task = asyncio.create_task(role.run())
    try:
        async with asyncio.timeout(90):
            while not await done():
                if task.done():
                    task.result()
                    raise AssertionError(f"{what}: the role ended early")
                await asyncio.sleep(0.25)
    finally:
        role.request_shutdown()
        if not task.done():
            await asyncio.wait_for(task, 30)


# -- the in-memory oracle --------------------------------------------------------------------------


async def _oracle(customer: str, bodies: list[bytes]) -> tuple[Any, list[str], dict[str, Any]]:
    stream = InMemoryEventStream(("0",))
    _publish(stream, bodies)
    ledger, outbox, aggregates = (
        InMemoryLedgerStore(),
        InMemoryOutboxStore(),
        InMemoryAggregateStore(),
    )
    archive = InMemoryObjectStore()
    key = resolve_pseudonym_key(ArchiveSettings(), env="local")
    deps = PipelineDeps(
        quarantine=BlobQuarantineSink(InMemoryObjectStore()),
        archive=BlobArchiveSink(archive, cloud="commercial", pseudonym_key=key),
        ledger=CostLedgerSink(CostLedger(ledger), OutboxWriter(outbox), PriceTable([])),
        markers=FakeMarkerStore(),
        watermarks=FakeWatermarkStore(),
        cloud="commercial",
    )
    consumer = IngestionConsumer(stream.consumer("normalizer"), deps, IngestionSettings())

    async def consumed() -> bool:
        return stream.committed_offset("normalizer", "0") == str(len(bodies) - 1)

    task = asyncio.create_task(consumer.run(handle_signals=False))
    await _until(consumed, "oracle ingestion")
    consumer.request_shutdown()
    await asyncio.wait_for(task, 30)
    projection = AggregateProjection(
        store=aggregates,
        ledger=StoreLedgerSource(ledger),
        events=ArchiveTraceEventSource(ArchiveReader(archive)),
        prices=PriceTable([]),
    )
    reader = OutboxReader(outbox, InMemoryCheckpointStore())
    assert (await reader.drain(SINK_AGGREGATES, customer, projection.handle)).ok
    totals = await StoreLedgerReader(ledger).totals(customer, WINDOW)
    entries = sorted(e.id for e in outbox.entries(customer))
    documents = {
        doc_id: doc.model_dump(mode="json")
        for doc_id, doc in aggregates.documents(customer).items()
    }
    return totals, entries, documents


# -- the PostgreSQL run ----------------------------------------------------------------------------


def _configure(monkeypatch: pytest.MonkeyPatch, settings: PostgresSettings) -> None:
    assert settings.password is not None
    for name, value in {
        "NS_POSTGRES_HOST": settings.host,
        "NS_POSTGRES_PORT": str(settings.port),
        "NS_POSTGRES_DATABASE": settings.database,
        "NS_POSTGRES_USER": settings.user,
        "NS_POSTGRES_AUTH": "password",
        "NS_POSTGRES_PASSWORD": settings.password.get_secret_value(),
        "NS_POSTGRES_SCHEMA": settings.db_schema,
    }.items():
        monkeypatch.setenv(name, value)
    for name in ("NS_PLATFORM", "NS_INTERACTION_CONTENT_CONTAINER", "NS_LEDGER_PRICE_TABLE_FILE"):
        monkeypatch.delenv(name, raising=False)


def _forbid_azure(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    built: list[str] = []

    def tripwire(self: object, *_args: Any, **_kwargs: Any) -> None:
        built.append(type(self).__qualname__)
        raise AssertionError("an Azure client must not be built off Azure")

    for cls in (
        azure.cosmos.CosmosClient,
        azure.cosmos.aio.CosmosClient,
        azure.identity.DefaultAzureCredential,
        azure.identity.aio.DefaultAzureCredential,
        azure.storage.blob.aio.ContainerClient,
    ):
        monkeypatch.setattr(cls, "__init__", tripwire)
    return built


async def test_the_roles_on_postgres_equal_the_in_memory_run(
    pg_settings: PostgresSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    customer, bodies = _batch()
    totals, outbox_ids, documents = await _oracle(customer, bodies)
    assert totals and outbox_ids and documents  # the batch exercises all three

    settings = pg_settings.model_copy(update={"db_schema": f"ns_test_{uuid.uuid4().hex[:12]}"})
    db = PgDatabase(settings)
    stream = InMemoryEventStream(("0",))
    objects = {"archive": _Objects(), "quarantine": _Objects()}
    entries = [
        _Entry("postgres", postgres_registration.register),
        _Entry("memory", _in_memory_transport(stream, objects)),
    ]
    _configure(monkeypatch, settings)
    monkeypatch.setattr(registry_module, "entry_points", lambda *, group: entries)
    azure_clients = _forbid_azure(monkeypatch)
    cfg = factories.RuntimeConfig(
        Settings(env="local", platform=DeploymentTarget.KUBERNETES),
        WorkerSettings(tenant_id=str(uuid.uuid4()), object_id=str(uuid.uuid4()), poll_seconds=0.5),
        StoreSettings(),
        AuthSettings(customer_id=customer),  # type: ignore[arg-type]
    )
    try:
        await apply_migrations(db)
        _publish(stream, bodies)

        # The archive fails part way: the role dies with the batch uncommitted.
        objects["archive"].fail_after = 7
        async with ClientLifetime() as lifetime:
            role = await factories.BUILDERS["ingestion"](cfg, lifetime)
            with pytest.raises(Exception, match=r"archive went away|ended without"):
                await asyncio.wait_for(role.run(), 60)
        assert stream.committed_offset("normalizer", "0") != str(len(bodies) - 1)

        async def consumed() -> bool:
            return stream.committed_offset("normalizer", "0") == str(len(bodies) - 1)

        async with ClientLifetime() as lifetime:
            role = await factories.BUILDERS["ingestion"](cfg, lifetime)
            await _run_until(role, consumed, "ingestion")

        outbox = PgOutboxStore(db, settle_seconds=0)
        checkpoints = PgCheckpointStore(db)
        stored = await outbox.read_after(customer, None, 10_000)
        assert sorted(s.entry.id for s in stored) == outbox_ids
        mine = await StoreLedgerReader(_ledger(db)).totals(customer, WINDOW)
        assert mine == totals

        last = stored[-1].cursor
        for role_name, sink in (("aggregates", SINK_AGGREGATES), ("projections", SINK_CATALOG)):

            async def drained(sink: str = sink) -> bool:
                return await checkpoints.get(sink, customer) == last

            async with ClientLifetime() as lifetime:
                role = await factories.BUILDERS[role_name](cfg, lifetime)
                await _run_until(role, drained, role_name)

        rows = PgCollection(db, "aggregates", fields=("doc_type", "id"))
        found = await rows.query(
            {"customer_id": customer}, PgQuery(limit=100_000, eq=(("doc_type", "aggregate"),))
        )
        theirs = {d["id"]: {k: v for k, v in d.items() if k != "_etag"} for d in found}
        assert theirs == documents

        await _lifecycle_targets_delete(cfg, db, customer)
        assert azure_clients == []
    finally:
        async with db.connection() as connection:
            await connection.execute(f'DROP SCHEMA IF EXISTS "{settings.db_schema}" CASCADE')
        await db.close()


def _ledger(db: PgDatabase) -> Any:
    from neurosphere_adapters_postgres.dataplane.ledger import PgLedgerStore

    return PgLedgerStore(db)


async def _lifecycle_targets_delete(
    cfg: factories.RuntimeConfig, db: PgDatabase, customer: str
) -> None:
    """The role's own target composition over PostgreSQL removes a ledger entry."""
    entry = (await _ledger(db).list_entries(customer, WINDOW))[0]
    async with ClientLifetime() as lifetime:
        cosmos = await factories._cosmos(cfg, lifetime)  # pyright: ignore[reportPrivateUsage]
        registry = factories._lifecycle_targets(cfg, cosmos, lifetime)  # pyright: ignore[reportPrivateUsage]
        kinds = {t.target_kind: t for t in registry.targets()}
        assert set(kinds) == {"catalog", "ledger", "archive"}  # no interaction content store yet
        assert await kinds["ledger"].get(entry.id) is not None
        await kinds["ledger"].delete(entry.id)
        assert await kinds["ledger"].get(entry.id) is None
        with pytest.raises(RoleConfigError) as refused:
            await factories.role_factories(cfg, ("lifecycle",))["lifecycle"](lifetime)
    assert refused.value.reason == "platform_backend_missing"
