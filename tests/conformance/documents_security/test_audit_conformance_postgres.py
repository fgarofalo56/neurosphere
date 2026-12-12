"""``PostgresAuditStore`` on a real database: the shared checks, and what only the database shows.

Fixtures: ``tests/conformance/conftest.py``. Tampering and the replica-style writers use a schema
of their own.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_adapters_postgres.errors import SchemaDriftError
from neurosphere_adapters_postgres.foundation import audit as audit_module
from neurosphere_adapters_postgres.foundation.audit import PostgresAuditStore
from neurosphere_adapters_postgres.pool import PgConnection, PgDatabase
from neurosphere_adapters_postgres.schema import apply_migrations, verify_schema
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_api.audit.search_store import (
    AuditSearchFilter,
    RepositoryAuditSearchStore,
    SearchPosition,
    position_of,
)
from neurosphere_core.audit import (
    AuditRepository,
    InMemoryAuditStore,
    SequenceTakenError,
    TailPointer,
    compute_record_hash,
)
from neurosphere_core.errors import DependencyTransientError, ForbiddenError, NotFoundError

pytestmark = pytest.mark.portable

_CHECKS = Path(__file__).resolve().with_name("audit_checks.py")


def _load_checks() -> ModuleType:
    name = "conformance_audit_checks_postgres"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()


@pytest.fixture
def store(pg_database: PgDatabase) -> PostgresAuditStore:
    return PostgresAuditStore(pg_database)


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_audit_postgres_passes(name: str, store: PostgresAuditStore) -> None:
    await checks.CHECKS[name](store)


# --------------------------------------------------------------------------- errors


async def test_a_missing_tail_is_not_a_stale_one(store: PostgresAuditStore) -> None:
    with pytest.raises(NotFoundError):
        await store.write_tail(checks.pointer(checks.new_chain(), 1), if_match="unknown")


async def test_a_tail_that_vanishes_during_an_append_fails_closed(
    pg_database: PgDatabase, store: PostgresAuditStore
) -> None:
    chain = checks.new_chain()
    drafts = checks.helpers.mixed_drafts(3)
    await checks.repository(store).append(chain, drafts[0])

    class VanishingTail(PostgresAuditStore):
        async def write_tail(self, tail: TailPointer, *, if_match: str | None) -> None:
            async with pg_database.connection() as connection:
                await connection.execute("DELETE FROM audit_tail WHERE chain_id = $1", chain)
            await super().write_tail(tail, if_match=if_match)

    with pytest.raises(DependencyTransientError) as caught:
        await checks.repository(VanishingTail(pg_database)).append(chain, drafts[1])
    assert caught.value.reason == "audit_write_failed"

    repo = checks.repository(store)
    record = await repo.append(chain, drafts[2])
    assert record.sequence == 2
    assert (await repo.verify(chain)).ok


async def test_database_errors_are_neutral(
    pg_settings: PostgresSettings, pg_scratch_database: PgDatabase
) -> None:
    chain = checks.new_chain()
    body = checks.document(chain, 0)
    without_tables = PostgresAuditStore(pg_scratch_database)
    with pytest.raises(SchemaDriftError):
        await without_tables.create_record(chain, 0, body)

    closed = PgDatabase(pg_settings)
    await closed.close()
    unavailable = PostgresAuditStore(closed)
    for call in (
        unavailable.create_record(chain, 0, body),
        unavailable.read_record(chain, 0),
        unavailable.query_range(chain, 0, 1),
        unavailable.read_tail(chain),
        unavailable.write_tail(checks.pointer(chain, 0), if_match=None),
    ):
        with pytest.raises(DependencyTransientError) as caught:
            await call
        assert caught.value.reason == "postgres_unavailable"
    with pytest.raises(DependencyTransientError) as failed:
        await checks.repository(unavailable).append(chain, checks.helpers.mixed_drafts(1)[0])
    assert failed.value.reason == "audit_write_failed"


def test_every_statement_binds_the_chain() -> None:
    statements = {
        name: value
        for name, value in vars(audit_module).items()
        if isinstance(value, str) and '"audit"' in value and not name.startswith("__")
    }
    assert set(statements) == {"_CREATE", "_READ", "_RANGE"}
    create = statements.pop("_CREATE")
    assert create.startswith(
        'INSERT INTO "audit" ("chain_id", "id", "sequence", "doc", "etag") VALUES ($1::text,'
    )
    assert all(' WHERE "chain_id" = $1::text AND ' in sql for sql in statements.values())


async def test_the_stored_text_is_the_serialised_document(
    pg_database: PgDatabase, store: PostgresAuditStore
) -> None:
    chain = checks.new_chain()
    body = {"zeta": "é" + chr(0), "chain_id": chain, "sequence": 0, "alpha": {"z": 1e-7, "a": 1.0}}
    await store.create_record(chain, 0, body)
    async with pg_database.connection() as connection:
        text = await connection.fetchval("SELECT doc::text FROM audit WHERE chain_id = $1", chain)
    assert text == json.dumps(body)


# --------------------------------------------------------------------------- concurrent writers


class _CountingStore(PostgresAuditStore):
    collisions = 0

    async def create_record(
        self, chain_id: str, sequence: int, document: Mapping[str, Any]
    ) -> None:
        try:
            await super().create_record(chain_id, sequence, document)
        except SequenceTakenError:
            self.collisions += 1
            raise


async def test_twenty_writers_produce_one_gap_free_chain(pg_settings: PostgresSettings) -> None:
    """Each writer has its own connection pool and lock registry, as 20 replicas would.

    The retry budget is raised: every collision round has one winner, so with 20 writers that
    never pause, a writer can lose more than the default 64 rounds by chance.
    """
    chain, writers, each = checks.new_chain(), 20, 5
    settings = pg_settings.model_copy(update={"pool_max": 1})
    databases = [PgDatabase(settings) for _ in range(writers)]
    stores = [_CountingStore(db) for db in databases]
    drafts = checks.helpers.mixed_drafts(writers * each)

    async def write(number: int) -> list[int]:
        repo = checks.repository(stores[number], max_attempts=2000)
        mine = drafts[number * each : (number + 1) * each]
        return [(await repo.append(chain, draft)).sequence for draft in mine]

    try:
        written = await asyncio.gather(*(write(n) for n in range(writers)))
        result = await checks.repository(stores[0]).verify(chain)
        tail = await stores[0].read_tail(chain)
        stored = [d["sequence"] for d in await stores[0].query_range(chain, 0, 500)]
    finally:
        await asyncio.gather(*(db.close() for db in databases))
    everything = list(range(writers * each))
    assert sum(s.collisions for s in stores) > 0  # the writers did compete in the database
    assert all(mine == sorted(mine) for mine in written)
    assert sorted(s for mine in written for s in mine) == everything
    assert stored == everything
    assert (result.ok, result.records_checked) == (True, writers * each)
    assert tail is not None
    assert tail.tail.sequence == everything[-1]


# --------------------------------------------------------------------------- tampering


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit SET doc = '{}' WHERE chain_id = $1",
        "UPDATE audit SET sequence = sequence + 10 WHERE chain_id = $1",
        "DELETE FROM audit WHERE chain_id = $1",
        "TRUNCATE audit",
    ],
)
async def test_the_database_refuses_changes(
    pg_database: PgDatabase, store: PostgresAuditStore, statement: str
) -> None:
    chain = checks.new_chain()
    repo = checks.repository(store)
    for draft in checks.helpers.mixed_drafts(3):
        await repo.append(chain, draft)
    with pytest.raises(ForbiddenError):
        async with pg_database.connection() as connection:
            await connection.execute(statement, *([chain] if "$1" in statement else []))
    result = await repo.verify(chain)
    assert (result.ok, result.records_checked) == (True, 3)


@asynccontextmanager
async def _triggers_off(db: PgDatabase) -> AsyncIterator[PgConnection]:
    """What only the table owner or a superuser can do. One transaction, in the schema of ``db``."""
    async with db.connection() as connection, connection.transaction():
        await connection.execute("ALTER TABLE audit DISABLE TRIGGER USER")
        yield connection
        for trigger in ("ns_audit_no_change", "ns_audit_no_truncate"):
            await connection.execute(f"ALTER TABLE audit ENABLE ALWAYS TRIGGER {trigger}")


async def _rewrite(connection: PgConnection, chain: str, sequence: int, body: Any) -> None:
    await connection.execute(
        "UPDATE audit SET doc = $3::text::json WHERE chain_id = $1 AND sequence = $2",
        chain,
        sequence,
        json.dumps(body),
    )


async def _insert(connection: PgConnection, chain: str, sequence: int, body: Any) -> None:
    await connection.execute(
        "INSERT INTO audit (chain_id, id, sequence, doc, etag)"
        " VALUES ($1, 'rec-' || lpad($2::bigint::text, 20, '0'), $2, $3::text::json, 'forged')",
        chain,
        sequence,
        json.dumps(body),
    )


async def _alter(connection: PgConnection, chain: str, records: list[dict[str, Any]]) -> None:
    await _rewrite(connection, chain, 2, {**records[2], "operation": "nothing.happened"})


async def _alter_and_rehash(
    connection: PgConnection, chain: str, records: list[dict[str, Any]]
) -> None:
    forged = {**records[2], "operation": "nothing.happened"}
    await _rewrite(connection, chain, 2, {**forged, "record_hash": compute_record_hash(forged)})


async def _alter_last_and_rehash(
    connection: PgConnection, chain: str, records: list[dict[str, Any]]
) -> None:
    forged = {**records[-1], "operation": "nothing.happened"}
    await _rewrite(connection, chain, 5, {**forged, "record_hash": compute_record_hash(forged)})


async def _remove(connection: PgConnection, chain: str, records: list[dict[str, Any]]) -> None:
    await connection.execute("DELETE FROM audit WHERE chain_id = $1 AND sequence = 2", chain)


async def _remove_last(connection: PgConnection, chain: str, records: list[dict[str, Any]]) -> None:
    await connection.execute("DELETE FROM audit WHERE chain_id = $1 AND sequence = 5", chain)


async def _remove_all(connection: PgConnection, chain: str, records: list[dict[str, Any]]) -> None:
    await connection.execute("TRUNCATE audit")


async def _insert_between(
    connection: PgConnection, chain: str, records: list[dict[str, Any]]
) -> None:
    """Renumber the later records, documents included, and put a hashed forgery in the gap."""
    for record in reversed(records[2:]):
        moved = record["sequence"] + 1
        await connection.execute(
            "UPDATE audit SET sequence = $3, id = 'rec-' || lpad($3::bigint::text, 20, '0'),"
            " doc = $4::text::json WHERE chain_id = $1 AND sequence = $2",
            chain,
            record["sequence"],
            moved,
            json.dumps({**record, "sequence": moved}),
        )
    forged = {**records[2], "operation": "nothing.happened"}
    await _insert(connection, chain, 2, {**forged, "record_hash": compute_record_hash(forged)})


async def _insert_after(
    connection: PgConnection, chain: str, records: list[dict[str, Any]]
) -> None:
    await _insert(connection, chain, 6, {**records[5], "sequence": 6})


async def _renumber_the_column(
    connection: PgConnection, chain: str, records: list[dict[str, Any]]
) -> None:
    """The document is untouched, so only the store can see that it is in the wrong slot."""
    await connection.execute(
        "UPDATE audit SET sequence = 60 WHERE chain_id = $1 AND sequence = 2", chain
    )


@pytest.mark.parametrize(
    ("tamper", "reason", "index"),
    [
        (_alter, "record_hash_mismatch", 2),
        (_alter_and_rehash, "previous_hash_mismatch", 3),
        (_alter_last_and_rehash, "tail_mismatch", 6),
        (_remove, "sequence_mismatch", 2),
        (_remove_last, "tail_mismatch", 5),
        (_remove_all, "tail_mismatch", 0),
        (_insert_between, "record_hash_mismatch", 3),
        (_insert_after, "record_hash_mismatch", 6),
        (_renumber_the_column, "sequence_mismatch", 2),
    ],
)
async def test_tampering_is_detected(
    pg_scratch_database: PgDatabase, tamper: Any, reason: str, index: int
) -> None:
    await apply_migrations(pg_scratch_database)
    store = PostgresAuditStore(pg_scratch_database)
    repo, chain = checks.repository(store), checks.new_chain()
    for draft in checks.helpers.mixed_drafts(6):
        await repo.append(chain, draft)
    assert (await repo.verify(chain)).ok

    async with _triggers_off(pg_scratch_database) as connection:
        await tamper(connection, chain, await store.query_range(chain, 0, 100))

    result = await repo.verify(chain)
    assert (result.ok, result.reason, result.first_invalid_index) == (False, reason, index)
    await verify_schema(pg_scratch_database)  # the schema check cannot tell; the chain can


async def _slot_holds_another_sequence(
    connection: PgConnection, chain: str, records: list[dict[str, Any]]
) -> None:
    """Links to the tail, so only the slot gives it away."""
    forged = {**records[2], "sequence": 99, "previous_hash": records[2]["record_hash"]}
    await _insert(connection, chain, 3, {**forged, "record_hash": compute_record_hash(forged)})


async def _slot_holds_another_chain(
    connection: PgConnection, chain: str, records: list[dict[str, Any]]
) -> None:
    await _insert(connection, chain, 3, {**records[2], "sequence": 3, "chain_id": "foreign"})


async def _slot_holds_no_object(
    connection: PgConnection, chain: str, records: list[dict[str, Any]]
) -> None:
    await _insert(connection, chain, 3, ["foreign"])


async def _slot_has_another_id(
    connection: PgConnection, chain: str, records: list[dict[str, Any]]
) -> None:
    await _insert(connection, chain, 3, {**records[2], "sequence": 3})
    await connection.execute(
        "UPDATE audit SET id = 'rec-99' WHERE chain_id = $1 AND sequence = 3", chain
    )


async def _id_has_another_slot(
    connection: PgConnection, chain: str, records: list[dict[str, Any]]
) -> None:
    await _insert(connection, chain, 3, {**records[2], "sequence": 99})
    await connection.execute(
        "UPDATE audit SET sequence = 99 WHERE chain_id = $1 AND sequence = 3", chain
    )


async def _unanchored_record_is_renumbered(
    connection: PgConnection, chain: str, records: list[dict[str, Any]]
) -> None:
    await _rewrite(connection, chain, 3, {**records[3], "sequence": 99})


async def _unanchored_record_changes_chain(
    connection: PgConnection, chain: str, records: list[dict[str, Any]]
) -> None:
    await _rewrite(connection, chain, 3, {**records[3], "chain_id": "foreign"})


async def _search(repo: AuditRepository, chain: str) -> list[int]:
    everything = AuditSearchFilter(
        since=datetime(2020, 1, 1, tzinfo=UTC), until=datetime(2100, 1, 1, tzinfo=UTC)
    )
    store = RepositoryAuditSearchStore(repo)
    return [r.sequence for r in await store.search(chain, everything, before=None, limit=100)]


async def _chain_with_lost_tail_write(store: PostgresAuditStore, chain: str) -> None:
    """Records 0 to 3, and a tail that still names record 2."""
    drafts = checks.helpers.mixed_drafts(4)
    for draft in drafts[:3]:
        await checks.repository(store).append(chain, draft)
    await checks.repository(checks.TailNeverMoves(store)).append(chain, drafts[3])


@pytest.mark.parametrize(
    ("tamper", "lost_tail_write", "column"),
    [
        (_slot_holds_another_sequence, False, 3),
        (_slot_holds_another_chain, False, 3),
        (_slot_holds_no_object, False, 3),
        (_slot_has_another_id, False, 3),
        (_id_has_another_slot, False, 99),
        (_unanchored_record_is_renumbered, True, 3),
        (_unanchored_record_changes_chain, True, 3),
    ],
)
async def test_tampering_past_the_tail_is_visible(
    pg_scratch_database: PgDatabase, tamper: Any, lost_tail_write: bool, column: int
) -> None:
    """The tail names record 2, so only the row in the next slot can give the change away."""
    await apply_migrations(pg_scratch_database)
    store = PostgresAuditStore(pg_scratch_database)
    repo, chain = checks.repository(store, max_attempts=3), checks.new_chain()
    if lost_tail_write:
        await _chain_with_lost_tail_write(store, chain)
    else:
        for draft in checks.helpers.mixed_drafts(3):
            await repo.append(chain, draft)
    records = await store.query_range(chain, 0, 100)
    tail = await store.read_tail(chain)
    async with _triggers_off(pg_scratch_database) as connection:
        await tamper(connection, chain, records)

    result = await repo.verify(chain)
    assert (result.ok, result.reason, result.first_invalid_index) == (False, "invalid_record", 3)
    # The slot is reported, and nothing of the document in it.
    assert await store.read_record(chain, 3) == {"chain_id": chain, "sequence": 3}
    stub = {"chain_id": chain, "sequence": column}
    assert await store.query_range(chain, 0, 100) == [*records[:3], stub]
    with pytest.raises(DependencyTransientError) as unreadable:
        await repo.read_range(chain)
    assert unreadable.value.reason == "audit_record_invalid"
    with pytest.raises(DependencyTransientError) as blocked:
        await repo.append(chain, checks.helpers.mixed_drafts(1)[0])
    assert blocked.value.reason == "audit_chain_broken"
    assert await store.read_tail(chain) == tail
    # This search starts at the tail, whatever the store: it never reaches the slot.
    assert await _search(repo, chain) == [2, 1, 0]


async def test_two_rows_that_block_one_slot_are_reported(
    pg_scratch_database: PgDatabase,
) -> None:
    """One row has the id of slot 0 and another one its sequence."""
    await apply_migrations(pg_scratch_database)
    store, chain = PostgresAuditStore(pg_scratch_database), checks.new_chain()
    for sequence in (0, 1):
        await store.create_record(chain, sequence, checks.document(chain, sequence))
    async with _triggers_off(pg_scratch_database) as connection:
        for old, new in ((0, 2), (1, 0)):
            await connection.execute(
                "UPDATE audit SET sequence = $3 WHERE chain_id = $1 AND sequence = $2",
                chain,
                old,
                new,
            )
    stubs = [checks.document(chain, sequence) for sequence in (0, 2)]
    assert await store.read_record(chain, 0) == stubs[0]
    assert await store.query_range(chain, 0, 10) == stubs
    repo = checks.repository(store)
    result = await repo.verify(chain)
    assert (result.ok, result.reason, result.first_invalid_index) == (False, "invalid_record", 0)
    with pytest.raises(DependencyTransientError) as blocked:
        await repo.append(chain, checks.helpers.mixed_drafts(1)[0])
    assert blocked.value.reason == "audit_chain_broken"


async def test_an_unanchored_record_with_changed_content_never_verifies(
    pg_scratch_database: PgDatabase,
) -> None:
    """It is in its own slot, so the store returns it. The hash gives it away."""
    await apply_migrations(pg_scratch_database)
    store = PostgresAuditStore(pg_scratch_database)
    repo, chain = checks.repository(store), checks.new_chain()
    await _chain_with_lost_tail_write(store, chain)
    altered = {**(await store.query_range(chain, 3, 4))[0], "operation": "nothing.happened"}
    async with _triggers_off(pg_scratch_database) as connection:
        await _rewrite(connection, chain, 3, altered)
    assert await store.read_record(chain, 3) == altered
    for _ in range(2):  # the second time, an append has moved the tail past the record
        result = await repo.verify(chain)
        assert (result.ok, result.reason) == (False, "record_hash_mismatch")
        assert result.first_invalid_index == 3
        await repo.append(chain, checks.helpers.mixed_drafts(1)[0])


async def test_tampering_below_the_tail_stops_reads_and_search(
    pg_scratch_database: PgDatabase,
) -> None:
    await apply_migrations(pg_scratch_database)
    store = PostgresAuditStore(pg_scratch_database)
    repo, chain = checks.repository(store), checks.new_chain()
    for draft in checks.helpers.mixed_drafts(3):
        await repo.append(chain, draft)
    foreign = {**(await store.query_range(chain, 1, 2))[0], "chain_id": "foreign"}
    async with _triggers_off(pg_scratch_database) as connection:
        await _rewrite(connection, chain, 1, foreign)

    result = await repo.verify(chain)
    assert (result.ok, result.reason, result.first_invalid_index) == (False, "invalid_record", 1)
    assert await store.read_record(chain, 1) == {"chain_id": chain, "sequence": 1}
    for call in (repo.read_range(chain), _search(repo, chain)):
        with pytest.raises(DependencyTransientError) as caught:
            await call
        assert caught.value.reason == "audit_record_invalid"


async def test_a_record_moved_into_another_chain_is_reported_without_its_content(
    pg_scratch_database: PgDatabase,
) -> None:
    """The chain it lands in is empty and has no tail."""
    await apply_migrations(pg_scratch_database)
    store = PostgresAuditStore(pg_scratch_database)
    repo, chain, other = checks.repository(store), checks.new_chain(), checks.new_chain()
    await repo.append(other, checks.helpers.mixed_drafts(1)[0])
    async with _triggers_off(pg_scratch_database) as connection:
        await connection.execute("UPDATE audit SET chain_id = $1 WHERE chain_id = $2", chain, other)
    stub = {"chain_id": chain, "sequence": 0}
    assert await store.query_range(chain, 0, 10) == [stub]
    assert await store.read_record(chain, 0) == stub
    landed, left = await repo.verify(chain), await repo.verify(other)
    assert (landed.ok, landed.reason) == (False, "invalid_record")
    assert (left.ok, left.reason) == (False, "tail_mismatch")
    with pytest.raises(DependencyTransientError) as blocked:
        await repo.append(chain, checks.helpers.mixed_drafts(1)[0])
    assert blocked.value.reason == "audit_chain_broken"


# --------------------------------------------------------------------------- audit search


async def _pages(
    search: RepositoryAuditSearchStore, chain: str, flt: AuditSearchFilter, limit: int
) -> list[list[dict[str, Any]]]:
    pages: list[list[dict[str, Any]]] = []
    before: SearchPosition | None = None
    while page := await search.search(chain, flt, before=before, limit=limit):
        pages.append([record.model_dump(mode="json") for record in page])
        before = position_of(page[-1])
    return pages


async def test_audit_search_pages_equal_the_in_memory_ones(store: PostgresAuditStore) -> None:
    chain, count, start = checks.new_chain(), 23, datetime(2026, 10, 10, 17, 0, tzinfo=UTC)
    searches: list[RepositoryAuditSearchStore] = []
    for backend in (InMemoryAuditStore(), store):
        repo: AuditRepository = checks.repository(
            backend,
            clock=checks.helpers.StepClock(start),
            id_factory=checks.helpers.sequential_ids(),
        )
        for draft in checks.helpers.mixed_drafts(count):
            await repo.append(chain, draft)
        searches.append(RepositoryAuditSearchStore(repo))

    whole: dict[str, Any] = {"since": start, "until": start + timedelta(hours=1)}
    part: dict[str, Any] = {
        "since": start + timedelta(milliseconds=5),
        "until": start + timedelta(milliseconds=15),
    }
    expected = {
        AuditSearchFilter(**whole): count,
        AuditSearchFilter(**part): 10,
        AuditSearchFilter(**whole, kind="denied"): 6,
        AuditSearchFilter(**whole, outcome="succeeded"): None,
        AuditSearchFilter(**whole, operation="unknown"): 0,
    }
    for flt, total in expected.items():
        for limit in (1, 4, 100):
            memory, postgres = [await _pages(s, chain, flt, limit) for s in searches]
            assert postgres == memory
            assert total is None or sum(len(page) for page in postgres) == total
