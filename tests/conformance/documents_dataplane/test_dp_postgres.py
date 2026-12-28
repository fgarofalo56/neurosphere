"""The data-plane check tables on PostgreSQL, the shared price snapshot conformance, and what only
a database can show: keyset paging, shared ids across customers, the price facade's deadlock guard
and failure reasons.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from typing import Any

import pytest
from dp_support import CORE_TESTS, checks_of, load, names
from neurosphere_adapters_postgres.collection import PgCollection, PgQuery
from neurosphere_adapters_postgres.dataplane import common, lifecycle_delete, notifications
from neurosphere_adapters_postgres.dataplane import prices as prices_module
from neurosphere_adapters_postgres.dataplane.aggregates import PgAggregateStore
from neurosphere_adapters_postgres.dataplane.capture_policies import PgCapturePolicyStore
from neurosphere_adapters_postgres.dataplane.estate import (
    PgConnectorStatusRepository,
    PgUsageReportRepository,
)
from neurosphere_adapters_postgres.dataplane.interactions import PgInteractionIndex
from neurosphere_adapters_postgres.dataplane.ledger import PgLedgerStore
from neurosphere_adapters_postgres.dataplane.notifications import PgNotificationOutboxStore
from neurosphere_adapters_postgres.dataplane.prices import MAX_SNAPSHOTS, PgPriceSnapshotStore
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_core.admin.estate.repository import LeaseLostError
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError
from neurosphere_core.interactions.models import InteractionStoreError
from neurosphere_core.notifications import cosmos_store as cosmos_notifications
from neurosphere_core.pricing import cosmos_store as cosmos_prices
from neurosphere_workers.ingestion import cosmos_stores
from neurosphere_workers.postgres_stores import ingestion as pg_ingestion
from neurosphere_workers.postgres_stores.quarantine import PgCandidateQuarantine

pytestmark = pytest.mark.portable

prices: Any = load("dp_price_checks", CORE_TESTS / "pricing_cosmos" / "conformance.py")


class _Lifecycle:
    def __init__(self, db: PgDatabase) -> None:
        self.db = db
        self._ledger = PgCollection(db, "cost-ledger")
        self._catalog = PgCollection(db, "catalog")

    def ledger(self, customer: str) -> Any:
        return lifecycle_delete.PgLedgerLifecycleBackend(self.db, customer_id=customer)

    def catalog(self, cloud: str, customer: str) -> Any:
        return lifecycle_delete.PgCatalogLifecycleBackend(
            self.db, cloud=cloud, customer_id=customer
        )

    async def seed_ledger(self, doc: dict[str, Any]) -> None:
        await self._ledger.insert({"customer_id": doc["customer_id"]}, doc)

    async def seed_catalog(self, doc: dict[str, Any]) -> None:
        await self._catalog.insert({"domain": doc["domain"]}, doc)


def _quarantine(db: PgDatabase) -> Any:
    rows = PgCollection(db, "catalog_quarantine")

    async def read(customer_id: str, domain_id: str) -> list[Any]:
        record = checks_of("quarantine").CandidateQuarantineRecord
        found = await rows.query(
            {"customer_id": customer_id, "domain_id": domain_id}, PgQuery(limit=50)
        )
        return [record.model_validate(common.body_of(doc)) for doc in found]

    return PgCandidateQuarantine(db), read


def _estate(db: PgDatabase) -> Any:
    statuses = PgConnectorStatusRepository(db)
    return statuses.leases, statuses, PgUsageReportRepository(db, statuses.leases)


WORLDS: dict[str, Any] = {
    "ledger": PgLedgerStore,
    "aggregates": PgAggregateStore,
    "ingestion": lambda db: (
        pg_ingestion.PgAcceptedMarkerStore(db),
        pg_ingestion.PgWatermarkStore(db),
    ),
    "quarantine": _quarantine,
    "lifecycle_delete": _Lifecycle,
    "interaction": PgInteractionIndex,
    "capture_policy": PgCapturePolicyStore,
    "notification": PgNotificationOutboxStore,
    "estate": _estate,
}
NAMES = names()


@pytest.mark.parametrize(("family", "name"), NAMES, ids=[f"{f}-{n}" for f, n in NAMES])
async def test_postgres_passes(
    family: str, name: str, pg_database: PgDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(common, "PAGE_SIZE", 4)  # every list read crosses page boundaries
    await checks_of(family).CHECKS[name](WORLDS[family](pg_database))


# -- price snapshots ------------------------------------------------------------------------


@pytest.fixture
def loop_thread() -> Iterator[asyncio.AbstractEventLoop]:
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    try:
        yield loop
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)
        loop.close()


@pytest.fixture
def price_store(
    pg_settings: PostgresSettings, loop_thread: asyncio.AbstractEventLoop
) -> Iterator[PgPriceSnapshotStore]:
    """An empty table and a pool owned by a loop on another thread, as in the API."""
    db = PgDatabase(pg_settings)

    async def empty() -> None:
        async with db.connection() as connection:
            await connection.execute('DELETE FROM "price_snapshots"')

    asyncio.run_coroutine_threadsafe(empty(), loop_thread).result(30)
    try:
        yield PgPriceSnapshotStore(db, loop=loop_thread)
    finally:
        asyncio.run_coroutine_threadsafe(db.close(), loop_thread).result(30)


@pytest.mark.parametrize("name", sorted(prices.CHECKS))
def test_price_snapshots_pass_the_shared_conformance(
    name: str, price_store: PgPriceSnapshotStore
) -> None:
    prices.CHECKS[name](price_store)


async def test_the_price_store_refuses_the_loop_it_works_on(pg_database: PgDatabase) -> None:
    store = PgPriceSnapshotStore(pg_database, loop=asyncio.get_running_loop())
    with pytest.raises(RuntimeError, match=r"asyncio\.to_thread"):
        store.list_snapshots()
    assert await asyncio.to_thread(store.get, "no-such-snapshot") is None


def test_constants_match_the_cosmos_stores() -> None:
    assert MAX_SNAPSHOTS == cosmos_prices.MAX_SNAPSHOTS
    for name in ("DEFAULT_ROW_TTL_SECONDS", "DEDUP_TTL_MARGIN_SECONDS", "MAX_ROW_TTL_SECONDS"):
        assert getattr(notifications, name) == getattr(cosmos_notifications, name), name
    for source in ("src/1", "a?b#c"):
        assert pg_ingestion._watermark_id(source) == cosmos_stores._watermark_id(source)  # pyright: ignore[reportPrivateUsage]


# -- only a database can show these ---------------------------------------------------------


@pytest.mark.parametrize("container", ["cost-ledger", "aggregates"])
async def test_pages_return_every_row_once_from_the_id_index(
    container: str, pg_database: PgDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(common, "PAGE_SIZE", 3)
    rows = PgCollection(pg_database, container, fields=("id",))
    partition = {"customer_id": f"paging-{container}"}
    ids = ["a", "B", "a-1", "a_1", "Z", "z", "10", "9", "é", "e", "aa"]
    for document_id in ids:
        await rows.insert(partition, {**partition, "id": document_id})

    seen = [str(doc["id"]) async for doc in common.pages(rows, partition)]

    assert seen == sorted(ids)  # code point order, as before; each once
    read = rows._statements.query(  # pyright: ignore[reportPrivateUsage]
        partition, PgQuery(limit=3, order="id", after="a")
    )
    async with pg_database.connection() as connection, connection.transaction():
        await connection.execute("SET LOCAL enable_seqscan = off")
        await connection.execute("SET LOCAL enable_bitmapscan = off")
        plan = "\n".join(r[0] for r in await connection.fetch(f"EXPLAIN {read.sql}", *read.args))
    assert f"{container.replace('-', '_')}_id_idx" in plan
    assert "Sort" not in plan


def test_a_price_read_that_times_out_is_transient_and_cancelled(
    price_store: PgPriceSnapshotStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    cancelled = threading.Event()

    async def hang(_snapshot_id: str) -> None:
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    monkeypatch.setattr(prices_module, "_SYNC_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(price_store._rows, "get", hang)  # pyright: ignore[reportPrivateUsage]

    with pytest.raises(DependencyTransientError) as failed:
        price_store.get("snapshot-x")

    assert failed.value.reason == "price_snapshot_store_unavailable"
    assert cancelled.wait(5)


async def test_two_customers_with_one_candidate_id_keep_two_records(
    pg_database: PgDatabase,
) -> None:
    checks = checks_of("quarantine")
    sink, read = _quarantine(pg_database)
    one, two = checks.record("shared-a"), checks.record("shared-b")
    two = two.model_copy(update={"id": one.id})
    await sink.write(one)
    await sink.write(two)
    assert await read("shared-a", "dom-a") == [one]
    assert await read("shared-b", "dom-a") == [two]


async def test_due_across_customers_and_the_row_expiry(pg_database: PgDatabase) -> None:
    store = PgNotificationOutboxStore(pg_database, row_ttl_seconds=600)
    checks = checks_of("notification")
    delivery = checks.delivery("expiry-customer")
    entry, _ = await store.create_if_absent(delivery, dedup_window_seconds=7200)
    assert entry.ttl_seconds == 7200 + notifications.DEDUP_TTL_MARGIN_SECONDS
    done1 = await store.replace(entry, delivery)
    assert (done1).ttl_seconds == entry.ttl_seconds
    async with pg_database.connection() as connection:
        remaining = await connection.fetchval(
            "SELECT extract(epoch FROM expires_at - now())::float8"
            ' FROM "notification_outbox" WHERE customer_id = $1',
            "expiry-customer",
        )
        await connection.execute(
            "UPDATE \"notification_outbox\" SET expires_at = now() - interval '1 second'"
            " WHERE customer_id = $1",
            "expiry-customer",
        )
    assert entry.ttl_seconds - 60 < remaining <= entry.ttl_seconds
    assert await store.get("expiry-customer", delivery.notification_id.root) is None


async def test_a_usage_report_of_a_lost_lease_is_refused_across_tables(
    pg_database: PgDatabase,
) -> None:
    checks = checks_of("estate")
    leases, _, usage = _estate(pg_database)
    lease = await leases.acquire("fence-customer", "cfg-a", "A", now=checks.T0, ttl=checks.TTL)
    assert lease is not None
    with pytest.raises(LeaseLostError):
        await usage.put(checks.report("other-customer"), lease=lease, now=checks.T0)
    with pytest.raises(InvalidSchemaError) as illegal:
        await usage.get("fence-customer", "a/b")
    assert illegal.value.reason == "estate_id_invalid"


async def test_an_unreachable_database_has_each_stores_reason(
    pg_settings: PostgresSettings,
) -> None:
    db = PgDatabase(pg_settings.model_copy(update={"port": 1}))
    try:
        for call, reason in (
            (PgNotificationOutboxStore(db).get("c", "n"), "notification_store_unavailable"),
            (
                PgCapturePolicyStore(db).get("p", customer_id="c"),
                "capture_policy_store_unavailable",
            ),
            (PgConnectorStatusRepository(db).get("c", "cfg"), "estate_store_unavailable"),
        ):
            with pytest.raises(DependencyTransientError) as caught:
                await call
            assert caught.value.reason == reason
        with pytest.raises(InteractionStoreError) as index:
            await PgInteractionIndex(db).get("c", "d", "i")
        assert index.value.reason == "interaction_store_unavailable"
        sink, _ = _quarantine(db)
        with pytest.raises(DependencyTransientError) as quarantined:
            await sink.write(checks_of("quarantine").record("c"))
        assert quarantined.value.reason == "candidate_quarantine_unavailable"
    finally:
        await db.close()


async def test_hostile_values_stay_values(pg_database: PgDatabase) -> None:
    hostile = "x'; DROP TABLE cost_ledger; --"
    ledger = PgLedgerStore(pg_database)
    assert await ledger.read_entry(hostile, hostile) is None
    index = PgNotificationOutboxStore(pg_database)
    assert await index.list_deliveries(hostile, status=hostile, channel_id=hostile) == []
    assert await ledger.list_allocations("still-there") == []


async def test_a_failed_bucket_replace_changes_nothing(pg_database: PgDatabase) -> None:
    checks = checks_of("aggregates")
    store = PgAggregateStore(pg_database)
    start = checks.format_bucket(checks.NOW)
    before = [checks.point("atomic-a", "agent:a")]
    await store.replace_bucket("atomic-a", checks.DOMAIN, "hour", start, before)
    mixed = [checks.point("atomic-a", "agent:b"), checks.point("atomic-other", "agent:c")]
    with pytest.raises(InvalidSchemaError):
        await store.replace_bucket("atomic-a", checks.DOMAIN, "hour", start, mixed)
    found = await store.latest_subject_points(
        "atomic-a", checks.DOMAIN, "agent", ["agent:a", "agent:b"], checks.window()
    )
    assert list(found.points) == ["agent:a"]
