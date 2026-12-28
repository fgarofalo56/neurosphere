"""The outbox check table on PostgreSQL, then what only a database can show: paging under load,
the settle window, a slow writer and the writer timeout."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
from neurosphere_adapters_postgres.dataplane.outbox import PgOutboxRows
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_core.errors import NeuroSphereError
from neurosphere_workers.postgres_stores.checkpoint import PgRuntimeCheckpointStore
from neurosphere_workers.postgres_stores.outbox import PgCheckpointStore, PgOutboxStore

pytestmark = pytest.mark.portable


def _load() -> Any:
    name = "dp_outbox_checks"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).resolve().with_name("outbox_checks.py")
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load()


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_postgres_passes(name: str, pg_database: PgDatabase) -> None:
    world = (
        PgOutboxStore(pg_database, settle_seconds=0),
        PgCheckpointStore(pg_database),
        lambda customer: PgRuntimeCheckpointStore(pg_database, customer_id=customer),
    )
    await checks.CHECKS[name](world)


async def test_two_thousand_entries_from_four_writers(pg_database: PgDatabase) -> None:
    store = PgOutboxStore(pg_database, settle_seconds=0)
    customer = checks._customer()

    async def writer(n: int) -> None:
        for i in range(500):
            await store.append(checks.entry(customer, f"w{n}-{i:03d}"))

    await asyncio.gather(*(writer(n) for n in range(4)))
    seen = await checks.drain(store, customer, page=97)
    assert len(seen) == 2000 == len({s.entry.id for s in seen})
    assert [s.cursor for s in seen] == sorted(s.cursor for s in seen)


async def test_a_new_entry_is_hidden_until_the_window_passed(pg_database: PgDatabase) -> None:
    store = PgOutboxStore(pg_database, settle_seconds=2)
    customer = checks._customer()
    done1 = await store.append(checks.entry(customer, "a"))
    assert done1
    assert await store.read_after(customer, None, 10) == []
    await asyncio.sleep(3.1)
    assert [s.entry.id for s in await store.read_after(customer, None, 10)] == ["a"]


async def test_a_slow_commit_is_not_passed_by_a_reader(pg_database: PgDatabase) -> None:
    """The slow writer takes its ``ts`` first and commits last. A reader must not return the
    later entry before the earlier one is visible, or its cursor would skip it for good."""
    store = PgOutboxStore(pg_database, settle_seconds=4)
    rows = PgOutboxRows(pg_database, settle_seconds=4)
    customer = checks._customer()
    inserted, commit = asyncio.Event(), asyncio.Event()

    async def slow() -> None:
        async with rows.writer() as connection:
            document = checks.entry(customer, "slow").model_dump(mode="json")
            done6 = await rows.insert(connection, document)
            assert done6
            inserted.set()
            await commit.wait()

    task = asyncio.create_task(slow())
    await inserted.wait()
    await asyncio.sleep(1.1)
    done2 = await store.append(checks.entry(customer, "later"))
    assert done2
    assert await store.read_after(customer, None, 10) == []
    await asyncio.sleep(1.0)
    commit.set()
    await task
    await asyncio.sleep(4.2)
    assert [s.entry.id for s in await store.read_after(customer, None, 10)] == ["slow", "later"]


async def test_a_writer_slower_than_the_window_commits_nothing(pg_database: PgDatabase) -> None:
    rows = PgOutboxRows(pg_database, settle_seconds=2)
    assert rows.writer_timeout_ms == 1000
    customer = checks._customer()
    with pytest.raises(NeuroSphereError) as failed:
        async with rows.writer() as connection:
            document = checks.entry(customer, "stuck").model_dump(mode="json")
            await rows.insert(connection, document)
            await asyncio.sleep(1.8)  # idle in the transaction past the limit
    assert failed.value.reason in ("postgres_unavailable", "postgres_error")
    assert await PgOutboxStore(pg_database, settle_seconds=0).read_after(customer, None, 10) == []


async def test_a_slow_statement_and_a_pause_cannot_add_up_past_the_window(
    pg_database: PgDatabase,
) -> None:
    """Each step is under the 3 s limit of a 4 s window; together they are not, and an entry
    committed then could already be behind a reader."""
    rows = PgOutboxRows(pg_database, settle_seconds=4)
    customer = checks._customer()
    with pytest.raises(NeuroSphereError):
        async with rows.writer() as connection:
            document = checks.entry(customer, "slow-sum").model_dump(mode="json")
            await rows.insert(connection, document)
            await connection.execute("SELECT pg_sleep(2)")
            await asyncio.sleep(1.8)
    assert await PgOutboxStore(pg_database, settle_seconds=0).read_after(customer, None, 10) == []


async def test_the_default_window_bounds_the_writer(pg_database: PgDatabase) -> None:
    rows = PgOutboxRows(pg_database, settle_seconds=5)
    async with rows.writer() as connection:
        done3 = await connection.fetchval("SHOW statement_timeout")
        assert done3 == "4s"
        done4 = await connection.fetchval("SHOW idle_in_transaction_session_timeout")
        assert done4 == "4s"
        total = await connection.fetchval("SHOW transaction_timeout")
        assert total == "4s"
    async with pg_database.connection() as connection:
        done5 = await connection.fetchval("SHOW statement_timeout")
        assert done5 != "4s"


async def test_a_cancelled_write_commits_nothing_and_frees_its_connection(
    pg_settings: PostgresSettings,
) -> None:
    db = PgDatabase(pg_settings.model_copy(update={"pool_max": 1}))
    rows = PgOutboxRows(db, settle_seconds=0)
    customer = checks._customer()
    inserted = asyncio.Event()

    async def hang() -> None:
        async with rows.writer() as connection:
            await rows.insert(connection, checks.entry(customer, "a").model_dump(mode="json"))
            inserted.set()
            await asyncio.sleep(60)

    try:
        task = asyncio.create_task(hang())
        await inserted.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # The only connection of the pool is free again, and the insert was rolled back.
        store = PgOutboxStore(db, settle_seconds=0)
        assert await asyncio.wait_for(store.read_after(customer, None, 10), 10) == []
    finally:
        await db.close()
