"""The PostgreSQL foundation on a real database (PRP-89 item 1): what the unit tests cannot show.

Isolation, optimistic concurrency, expiry, transactions, the append-only audit table, the
migrations and the sweeper. Fixtures: ``tests/conformance/conftest.py``.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import uuid
from typing import Any

import pytest
from neurosphere_adapters_postgres.collection import PgCollection, PgQuery
from neurosphere_adapters_postgres.errors import SchemaDriftError
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.schema import (
    Migration,
    apply_migrations,
    declared_tables,
    load_migrations,
    verify_schema,
)
from neurosphere_adapters_postgres.schema.documents import (
    PostgresDocumentStore,
    PostgresLedgerStore,
)
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_adapters_postgres.ttl import TtlSweeper
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InternalError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
)
from neurosphere_core.migrations.models import MigrationLedger, MigrationTarget, ledger_id
from neurosphere_core.migrations.protocols import DocumentStore, LedgerStore
from neurosphere_core.platform.errors import AlreadyExistsError
from pydantic import SecretStr

pytestmark = pytest.mark.portable

FIELDS = ("status", "kind", "sort_key", "ref", "cloud", "customer_id", "doc_type")


def _unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


@pytest.fixture
def customer() -> dict[str, str]:
    return {"customer_id": _unique("cust")}


@pytest.fixture
def policy(pg_database: PgDatabase) -> PgCollection:
    return PgCollection(pg_database, "policy", fields=FIELDS)


@pytest.fixture
def reports(pg_database: PgDatabase) -> PgCollection:
    return PgCollection(pg_database, "reports", fields=FIELDS)


@pytest.fixture
def expiring(pg_database: PgDatabase) -> PgCollection:
    """A container with TTL on and no default, partitioned by customer."""
    return PgCollection(pg_database, "notification_outbox", fields=FIELDS)


async def _expire(db: PgDatabase, rows: PgCollection, partition: dict[str, str]) -> None:
    """Age every document of the partition past its expiry. The sweeper has not run."""
    async with db.connection() as connection:
        await connection.execute(
            f"UPDATE \"{rows.table.name}\" SET expires_at = now() - interval '1 second'"
            " WHERE customer_id = $1",
            partition["customer_id"],
        )


async def _raw_count(db: PgDatabase, table: str, customer_id: str) -> int:
    async with db.connection() as connection:
        return await connection.fetchval(
            f'SELECT count(*) FROM "{table}" WHERE customer_id = $1', customer_id
        )


# --------------------------------------------------------------------------- documents


async def test_document_round_trip(policy: PgCollection, customer: dict[str, str]) -> None:
    document = {
        "id": "Zoë/日本語:🚀",
        **customer,
        "text": "ß “quoted” back\\slash 'single'" + chr(0x2028),
        "nested": {"b": [1, 2.5, None, True], "a": {}},
        "ttl": 1,
    }
    created = await policy.insert(customer, {**document, "_etag": "ignored", "_ts": 5})
    created_etag = created.pop("_etag")
    assert created_etag not in ("", "ignored")
    assert created == document
    read = await policy.get(customer, "Zoë/日本語:🚀")
    assert read is not None
    etag = read.pop("_etag")
    assert read == document

    replaced = await policy.replace(customer, {**read, "text": "é"}, if_match=etag)
    assert replaced["text"] == "é"
    upserted = await policy.upsert(customer, document)
    assert len({etag, replaced["_etag"], upserted["_etag"]}) == 3
    await policy.delete(customer, "Zoë/日本語:🚀", if_match=upserted["_etag"])
    assert await policy.get(customer, "Zoë/日本語:🚀") is None


async def test_every_write_returns_a_quoted_etag_that_matches(
    pg_database: PgDatabase, expiring: PgCollection, customer: dict[str, str]
) -> None:
    """Quoted, as from Cosmos: an HTTP ``ETag`` header that comes back as ``If-Match`` matches."""
    document = {"id": "a", **customer}

    async def usable(written: dict[str, Any]) -> dict[str, Any]:
        assert re.fullmatch('"[0-9a-f]{32}"', written["_etag"])
        assert await expiring.get(customer, "a") == written
        assert await expiring.query(customer, PgQuery(limit=5)) == [written]
        return await expiring.replace(customer, document, if_match=written["_etag"])

    await usable(await usable(await expiring.insert(customer, document)))
    await usable(await expiring.upsert(customer, document))
    await _expire(pg_database, expiring, customer)
    await usable(await expiring.insert(customer, document))  # takes over the expired row
    await _expire(pg_database, expiring, customer)
    created = await usable(await expiring.upsert(customer, document))
    await expiring.delete(customer, "a", if_match=created["_etag"])

    async with expiring.transaction(customer) as tx:
        inserted = await tx.insert(document)
        replaced = await tx.replace(document, if_match=inserted["_etag"])
        upserted = await tx.upsert(document)
        locked = await tx.get_for_update("a")
        assert locked == upserted
    for written in (inserted, replaced):
        assert re.fullmatch('"[0-9a-f]{32}"', written["_etag"])
    last = await usable(upserted)
    async with expiring.transaction(customer) as tx:
        await tx.delete("a", if_match=last["_etag"])
    assert await expiring.get(customer, "a") is None


async def test_create_is_create_only(policy: PgCollection, customer: dict[str, str]) -> None:
    await policy.insert(customer, {"id": "a", **customer, "v": 1})
    with pytest.raises(AlreadyExistsError):
        await policy.insert(customer, {"id": "a", **customer, "v": 2})
    stored = await policy.get(customer, "a")
    assert stored is not None
    assert stored["v"] == 1


async def test_stale_and_missing_are_different(
    policy: PgCollection, customer: dict[str, str]
) -> None:
    document = {"id": "a", **customer, "v": 1}
    first = await policy.insert(customer, document)
    second = await policy.replace(customer, {**document, "v": 2}, if_match=first["_etag"])
    for etag in (first["_etag"], "", "never", "é", "nul" + chr(0)):
        with pytest.raises(StaleVersionError):
            await policy.replace(customer, {**document, "v": 3}, if_match=etag)
        with pytest.raises(StaleVersionError):
            await policy.delete(customer, "a", if_match=etag)
        with pytest.raises(NotFoundError):
            await policy.replace(customer, {**document, "id": "b"}, if_match=etag)
        with pytest.raises(NotFoundError):
            await policy.delete(customer, "b", if_match=etag)
    with pytest.raises(NotFoundError):
        await policy.delete(customer, "b")
    assert await policy.get(customer, "a") == second


async def test_values_the_database_cannot_hold(
    policy: PgCollection, customer: dict[str, str]
) -> None:
    for value in ("marker" + chr(0), chr(0xD800), float("nan"), object()):
        with pytest.raises(InvalidSchemaError) as caught:
            await policy.insert(customer, {"id": "a", **customer, "v": value})
        assert "marker" not in str(caught.value)
    assert await policy.get(customer, "a") is None


async def test_hostile_values_are_data(policy: PgCollection, customer: dict[str, str]) -> None:
    hostile = "x'; DROP TABLE policy; -- \" $1 {}"
    await policy.insert(customer, {"id": hostile, **customer, "status": hostile})
    await policy.insert(customer, {"id": "other", **customer, "status": "plain"})
    found = await policy.query(customer, PgQuery(limit=10, eq=(("status", hostile),)))
    assert [d["id"] for d in found] == [hostile]
    listed = PgQuery(limit=10, any_of=(("status", (hostile, "' OR '1'='1")),))
    assert len(await policy.query(customer, listed)) == 1


# --------------------------------------------------------------------------- isolation


async def test_customers_are_isolated(policy: PgCollection) -> None:
    a, b = {"customer_id": _unique("cust-a")}, {"customer_id": _unique("cust-b")}
    mine = await policy.insert(a, {"id": "same", **a, "status": "open", "owner": "a"})
    theirs = await policy.insert(b, {"id": "same", **b, "status": "open", "owner": "b"})
    await policy.insert(b, {"id": "only-b", **b, "status": "open"})

    assert await policy.get(a, "only-b") is None
    assert await policy.query(a, PgQuery(limit=100)) == [mine]
    with pytest.raises(NotFoundError):
        await policy.delete(a, "only-b")
    with pytest.raises(StaleVersionError):
        await policy.replace(a, {"id": "same", **a}, if_match=theirs["_etag"])
    async with policy.transaction(a) as tx:
        assert await tx.get("only-b") is None
        assert await tx.query(PgQuery(limit=100)) == [mine]
        with pytest.raises(InvalidSchemaError):
            await tx.upsert({"id": "x", **b})
    await policy.delete(a, "same")
    assert await policy.get(b, "same") == theirs


async def test_domains_are_isolated_through_keyset_paging(
    reports: PgCollection, customer: dict[str, str]
) -> None:
    domains = [{**customer, "domain_id": f"d{n}"} for n in range(3)]
    for number in range(30):
        partition = domains[number % 3]
        key = f"k{number:03d}"
        await reports.insert(partition, {"id": key, **partition, "sort_key": key})

    async def page_through(partitions: list[dict[str, str]]) -> list[dict[str, Any]]:
        seen: list[dict[str, Any]] = []
        after: str | None = None
        while True:
            query = PgQuery(limit=4, order="sort_key", after=after)
            if len(partitions) == 1:
                page = await reports.query(partitions[0], query)
            else:
                page = await reports.query_partitions(partitions, query)
            seen += page
            if len(page) < 4:
                return seen
            after = page[-1]["sort_key"]

    one = await page_through(domains[:1])
    assert [d["sort_key"] for d in one] == [f"k{n:03d}" for n in range(0, 30, 3)]
    assert {d["domain_id"] for d in one} == {"d0"}
    two = await page_through(domains[:2])
    assert [d["sort_key"] for d in two] == [f"k{n:03d}" for n in range(30) if n % 3 < 2]
    assert await page_through([{**customer, "domain_id": "other"}]) == []


async def test_several_partitions_are_matched_as_tuples(reports: PgCollection) -> None:
    """(a, d1) and (b, d2) must not also select (a, d2) or (b, d1)."""
    a, b = _unique("a"), _unique("b")
    pairs = [{"customer_id": c, "domain_id": d} for c in (a, b) for d in ("d1", "d2")]
    for pair in pairs:
        await reports.insert(pair, {"id": "r", **pair})
    found = await reports.query_partitions([pairs[0], pairs[3]], PgQuery(limit=10))
    assert {(d["customer_id"], d["domain_id"]) for d in found} == {(a, "d1"), (b, "d2")}


async def test_cross_partition_query_stays_in_one_customer_and_cloud(
    pg_database: PgDatabase,
) -> None:
    catalog = PgCollection(pg_database, "catalog", fields=FIELDS, allow_cross_partition=True)
    a, b = _unique("cust-a"), _unique("cust-b")
    for customer_id in (a, b):
        for cloud in ("commercial", "government"):
            for domain in ("d1", "d2"):
                partition = {"domain": f"{cloud}:{customer_id}:{domain}"}
                document = {"id": "entity:x", "cloud": cloud, "customer_id": customer_id}
                await catalog.insert(partition, {**document, **partition, "ref": "x"})
    query = PgQuery(limit=100, eq=(("ref", "x"),))
    found = await catalog.query_across_partitions(cloud="commercial", customer_id=a, query=query)
    assert {d["domain"] for d in found} == {f"commercial:{a}:d1", f"commercial:{a}:d2"}


@pytest.mark.parametrize(
    ("eq", "index"),
    [
        ((("doc_type", "alias"), ("ref", "x")), "catalog_ref_idx"),
        ((("alias_value", "x"),), "catalog_alias_value_idx"),
    ],
)
async def test_cross_partition_query_can_use_its_index(
    pg_database: PgDatabase, eq: tuple[tuple[str, str], ...], index: str
) -> None:
    catalog = PgCollection(pg_database, "catalog", fields=("doc_type", "ref", "alias_value"))
    statement = catalog._statements.query_across_partitions(
        cloud="commercial", customer_id="a", query=PgQuery(limit=2, eq=eq)
    )
    async with pg_database.connection() as connection, connection.transaction():
        await connection.execute("SET LOCAL enable_seqscan = off")
        plan = await connection.fetch(f"EXPLAIN {statement.sql}", *statement.args)
    assert index in "".join(row[0] for row in plan)


async def test_long_refs_and_aliases_are_stored_and_found(pg_database: PgDatabase) -> None:
    """A btree index on these fields would refuse the write (about 2,700 bytes)."""
    catalog = PgCollection(
        pg_database, "catalog", fields=("ref", "alias_value"), allow_cross_partition=True
    )
    customer_id, partition = _unique("cust"), {"domain": _unique("domain")}
    # Not repetitive: PostgreSQL would compress a repeated character below the limit.
    ref, alias = ("".join(uuid.uuid4().hex for _ in range(313))[:10_000] for _ in range(2))
    scope = {"cloud": "commercial", "customer_id": customer_id}
    stored = await catalog.insert(
        partition, {"id": "a", **partition, **scope, "ref": ref, "alias_value": alias}
    )
    for field, value in (("ref", ref), ("alias_value", alias)):
        query = PgQuery(limit=2, eq=((field, value),))
        assert await catalog.query_across_partitions(**scope, query=query) == [stored]
        other = PgQuery(limit=2, eq=((field, value[:-1]),))
        assert await catalog.query_across_partitions(**scope, query=other) == []


# --------------------------------------------------------------------------- queries


async def test_predicates_compare_typed_values(
    policy: PgCollection, customer: dict[str, str]
) -> None:
    values: list[Any] = ["5", 5, None, True, "true", ["5"], {"a": 1}]
    for position, value in enumerate(values):
        await policy.insert(customer, {"id": f"v{position}", **customer, "kind": value})
    await policy.insert(customer, {"id": "absent", **customer})

    async def ids(query: PgQuery) -> set[str]:
        return {d["id"] for d in await policy.query(customer, query)}

    for value, expected in (("5", "v0"), (5, "v1"), (None, "v2"), (True, "v3"), ("true", "v4")):
        assert await ids(PgQuery(limit=10, eq=(("kind", value),))) == {expected}
    assert await ids(PgQuery(limit=10, any_of=(("kind", ("5", True)),))) == {"v0", "v3"}
    assert await ids(PgQuery(limit=10, any_of=(("kind", ()),))) == set()
    assert await ids(PgQuery(limit=10, either=(("kind", 5), ("kind", None)))) == {"v1", "v2"}
    assert len(await policy.query(customer, PgQuery(limit=3))) == 3


async def test_order_is_code_point_order(
    pg_database: PgDatabase, policy: PgCollection, customer: dict[str, str]
) -> None:
    """Fails without ``COLLATE "C"``: the database default orders these differently."""
    keys = ["a", "B", "b", "A", "é", "z", "Z", "a-b", "ab", "a_b", "_", "1", "日", "🚀", "￮"]
    expected = sorted(keys)
    async with pg_database.connection() as connection:
        rows = await connection.fetch("SELECT k FROM unnest($1::text[]) AS k ORDER BY k", keys)
    assert [row["k"] for row in rows] != expected, "this database cannot show the difference"

    for position, key in enumerate(keys):
        await policy.insert(customer, {"id": f"r{position}", **customer, "sort_key": key})
    await policy.insert(customer, {"id": "unsorted", **customer})

    for descending in (False, True):
        ordered = expected[::-1] if descending else expected
        whole = PgQuery(limit=100, order="sort_key", descending=descending)
        assert [d["sort_key"] for d in await policy.query(customer, whole)] == ordered
        paged: list[str] = []
        while True:
            after = paged[-1] if paged else None
            query = PgQuery(limit=2, order="sort_key", descending=descending, after=after)
            page = await policy.query(customer, query)
            if not page:
                break
            paged += [d["sort_key"] for d in page]
        assert paged == ordered


# --------------------------------------------------------------------------- expiry


async def test_expired_rows_are_absent_before_any_sweep(
    pg_database: PgDatabase, expiring: PgCollection, customer: dict[str, str]
) -> None:
    document = {"id": "a", **customer, "v": 1}
    row = await expiring.insert(customer, document, ttl_seconds=3600)
    assert await expiring.get(customer, "a") == row
    await _expire(pg_database, expiring, customer)

    assert await expiring.get(customer, "a") is None
    assert await expiring.query(customer, PgQuery(limit=10)) == []
    assert await expiring.query_partitions([customer], PgQuery(limit=10)) == []
    with pytest.raises(NotFoundError):
        await expiring.replace(customer, document, if_match=row["_etag"])
    with pytest.raises(NotFoundError):
        await expiring.delete(customer, "a", if_match=row["_etag"])
    with pytest.raises(NotFoundError):
        await expiring.delete(customer, "a")
    async with expiring.transaction(customer) as tx:
        locked = await tx.get_for_update("a")
        assert locked is None
    assert await _raw_count(pg_database, "notification_outbox", customer["customer_id"]) == 1

    again = await expiring.insert(customer, {**document, "v": 2})
    assert again["v"] == 2
    with pytest.raises(AlreadyExistsError):
        await expiring.insert(customer, document)


async def test_upsert_over_an_expired_row_and_expiry_reset(
    pg_database: PgDatabase, expiring: PgCollection, customer: dict[str, str]
) -> None:
    document = {"id": "a", **customer}
    await expiring.insert(customer, document, ttl_seconds=3600)
    await _expire(pg_database, expiring, customer)
    row = await expiring.upsert(customer, document, ttl_seconds=3600)
    # A write without a TTL removes the previous expiry.
    await expiring.replace(customer, document, if_match=row["_etag"])
    async with pg_database.connection() as connection:
        expires_at = await connection.fetchval(
            "SELECT expires_at FROM notification_outbox WHERE customer_id = $1",
            customer["customer_id"],
        )
    assert expires_at is None


async def test_a_ttl_runs_out_by_itself(expiring: PgCollection, customer: dict[str, str]) -> None:
    await expiring.insert(customer, {"id": "a", **customer}, ttl_seconds=2)
    assert await expiring.get(customer, "a") is not None
    await asyncio.sleep(2.2)
    assert await expiring.get(customer, "a") is None


# --------------------------------------------------------------------------- concurrency


async def test_concurrent_replace_has_one_winner(
    policy: PgCollection, customer: dict[str, str]
) -> None:
    for _ in range(10):
        row = await policy.upsert(customer, {"id": "head", **customer, "writer": -1})
        results = await asyncio.gather(
            *(
                policy.replace(
                    customer, {"id": "head", **customer, "writer": n}, if_match=row["_etag"]
                )
                for n in range(20)
            ),
            return_exceptions=True,
        )
        winners = [r for r in results if isinstance(r, dict)]
        assert len(winners) == 1
        assert all(type(r) is StaleVersionError for r in results if not isinstance(r, dict))
        assert await policy.get(customer, "head") == winners[0]


async def test_no_update_is_lost(policy: PgCollection, customer: dict[str, str]) -> None:
    await policy.insert(customer, {"id": "n", **customer, "count": 0})

    async def add_one() -> None:
        while True:
            row = await policy.get(customer, "n")
            assert row is not None
            changed = {**row, "count": row["count"] + 1}
            try:
                await policy.replace(customer, changed, if_match=row["_etag"])
            except StaleVersionError:
                continue
            return

    await asyncio.gather(*(add_one() for _ in range(25)))
    row = await policy.get(customer, "n")
    assert row is not None
    assert row["count"] == 25


@pytest.mark.parametrize("over_expired", [False, True])
async def test_concurrent_insert_has_one_winner(
    pg_database: PgDatabase, expiring: PgCollection, customer: dict[str, str], over_expired: bool
) -> None:
    if over_expired:
        await expiring.insert(customer, {"id": "a", **customer}, ttl_seconds=60)
        await _expire(pg_database, expiring, customer)
    results = await asyncio.gather(
        *(expiring.insert(customer, {"id": "a", **customer, "n": n}) for n in range(20)),
        return_exceptions=True,
    )
    winners = [r for r in results if isinstance(r, dict)]
    assert len(winners) == 1
    assert all(type(r) is AlreadyExistsError for r in results if not isinstance(r, dict))
    assert await expiring.get(customer, "a") == winners[0]


async def test_replace_waiting_on_a_delete_reports_missing(
    policy: PgCollection, customer: dict[str, str]
) -> None:
    row = await policy.insert(customer, {"id": "a", **customer})
    async with policy.transaction(customer) as tx:
        await tx.delete("a")
        waiting = asyncio.create_task(
            policy.replace(customer, {"id": "a", **customer}, if_match=row["_etag"])
        )
        await asyncio.sleep(0.3)
        assert not waiting.done()
    with pytest.raises(NotFoundError):
        await waiting


async def _wait_until_blocked_by(db: PgDatabase, pid: int) -> None:
    """Return once another session waits for a lock that backend ``pid`` holds."""
    async with db.connection() as connection:
        for _ in range(500):
            if await connection.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_stat_activity a"
                " WHERE $1 = ANY(pg_blocking_pids(a.pid)))",
                pid,
            ):
                return
            await asyncio.sleep(0.01)
    pytest.fail("no session waits for the row lock")


@pytest.mark.parametrize("conditional", [False, True])
async def test_delete_waiting_on_an_update(
    pg_database: PgDatabase, policy: PgCollection, customer: dict[str, str], conditional: bool
) -> None:
    """Without ``if_match`` the updated row is deleted; with the old etag the delete is stale."""
    row = await policy.insert(customer, {"id": "a", **customer, "v": 1})
    if_match = row["_etag"] if conditional else None
    async with policy.transaction(customer) as tx:
        updated = await tx.upsert({"id": "a", **customer, "v": 2})
        waiting = asyncio.create_task(policy.delete(customer, "a", if_match=if_match))
        await _wait_until_blocked_by(pg_database, tx._connection.get_server_pid())
        assert not waiting.done()
    if conditional:
        with pytest.raises(StaleVersionError):
            await waiting
        assert await policy.get(customer, "a") == updated
    else:
        await waiting
        assert await policy.get(customer, "a") is None


# --------------------------------------------------------------------------- transactions


async def test_transaction_commits_both_or_neither(
    policy: PgCollection, customer: dict[str, str]
) -> None:
    head = await policy.insert(customer, {"id": "head", **customer, "v": 1})

    class FaultError(Exception):
        pass

    def fail() -> None:
        raise FaultError

    with pytest.raises(FaultError):
        async with policy.transaction(customer) as tx:
            await tx.insert({"id": "principal", **customer})
            await tx.replace({"id": "head", **customer, "v": 2}, if_match=head["_etag"])
            fail()
    assert await policy.get(customer, "principal") is None
    assert await policy.get(customer, "head") == head

    with pytest.raises(StaleVersionError):
        async with policy.transaction(customer) as tx:
            await tx.upsert({"id": "principal", **customer})
            await tx.replace({"id": "head", **customer, "v": 2}, if_match="old")
    assert await policy.get(customer, "principal") is None

    async with policy.transaction(customer) as tx:
        await tx.insert({"id": "principal", **customer})
        await tx.replace({"id": "head", **customer, "v": 2}, if_match=head["_etag"])
        assert await policy.get(customer, "principal") is None  # not visible yet
    assert await policy.get(customer, "principal") is not None
    stored = await policy.get(customer, "head")
    assert stored is not None
    assert stored["v"] == 2
    with pytest.raises(RuntimeError):
        await tx.get("head")


async def test_a_handled_conflict_keeps_the_transaction_usable(
    policy: PgCollection, customer: dict[str, str]
) -> None:
    await policy.insert(customer, {"id": "a", **customer})
    async with policy.transaction(customer) as tx:
        with pytest.raises(AlreadyExistsError):
            await tx.insert({"id": "a", **customer})
        with pytest.raises(NotFoundError):
            await tx.delete("missing")
        await tx.insert({"id": "b", **customer})
    assert await policy.get(customer, "b") is not None


async def test_a_swallowed_database_error_is_not_reported_as_committed(
    policy: PgCollection, customer: dict[str, str]
) -> None:
    """PostgreSQL answers COMMIT of a failed transaction with a silent rollback."""
    with pytest.raises(InternalError) as caught:
        async with policy.transaction(customer) as tx:
            await tx.insert({"id": "a", **customer})
            with pytest.raises(InvalidSchemaError):
                await tx.insert({"id": "b", **customer, "v": "nul" + chr(0)})
    assert caught.value.reason == "postgres_transaction_aborted"
    assert await policy.get(customer, "a") is None


async def test_row_lock_serialises_writers(policy: PgCollection, customer: dict[str, str]) -> None:
    await policy.insert(customer, {"id": "n", **customer, "count": 0})

    async def add_one() -> None:
        async with policy.transaction(customer) as tx:
            row = await tx.get_for_update("n")
            assert row is not None
            await tx.upsert({**row, "count": row["count"] + 1})

    await asyncio.gather(*(add_one() for _ in range(20)))
    row = await policy.get(customer, "n")
    assert row is not None
    assert row["count"] == 20


# --------------------------------------------------------------------------- audit table


async def _audit(db: PgDatabase, chain: str, sequence: int, document: dict[str, Any]) -> None:
    async with db.connection() as connection:
        await connection.execute(
            "INSERT INTO audit (chain_id, id, sequence, doc, etag) VALUES ($1, $2, $3, $4, $5)",
            chain,
            f"rec-{sequence}-{uuid.uuid4().hex}",
            sequence,
            document,
            uuid.uuid4().hex,
        )


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit SET etag = 'x'",
        "UPDATE audit SET etag = 'x' WHERE false",
        "DELETE FROM audit",
        "DELETE FROM audit WHERE false",
        "TRUNCATE audit",
        "INSERT INTO audit SELECT * FROM audit ON CONFLICT (chain_id, id) DO UPDATE SET etag = 'x'",
    ],
)
@pytest.mark.parametrize("role", ["origin", "replica"])
async def test_audit_records_cannot_change(
    pg_database: PgDatabase, statement: str, role: str
) -> None:
    chain = _unique("chain")
    await _audit(pg_database, chain, 1, {"a": 1})
    with pytest.raises(ForbiddenError):
        async with pg_database.connection() as connection, connection.transaction():
            await connection.execute(f"SET LOCAL session_replication_role = '{role}'")
            await connection.execute(statement)
    async with pg_database.connection() as connection:
        count = await connection.fetchval("SELECT count(*) FROM audit WHERE chain_id = $1", chain)
    assert count == 1


async def test_audit_sequence_is_unique_per_chain(pg_database: PgDatabase) -> None:
    chain = _unique("chain")
    await _audit(pg_database, chain, 1, {})
    await _audit(pg_database, _unique("chain"), 1, {})
    with pytest.raises(AlreadyExistsError):
        await _audit(pg_database, chain, 1, {})


async def test_audit_documents_keep_their_text(pg_database: PgDatabase) -> None:
    """``jsonb`` would reorder the keys and refuse U+0000."""
    chain = _unique("chain")
    document = {"zeta": 1, "alpha": {"z": "nul" + chr(0), "a": "é"}, "mid": 1.50}
    await _audit(pg_database, chain, 1, document)
    async with pg_database.connection() as connection:
        row = await connection.fetchrow(
            "SELECT doc, doc::text AS text FROM audit WHERE chain_id = $1", chain
        )
    assert row is not None
    assert row["text"] == json.dumps(document)
    assert list(row["doc"]) == ["zeta", "alpha", "mid"]
    assert row["doc"] == document


# --------------------------------------------------------------------------- migrations


async def test_migrated_schema_verifies(pg_database: PgDatabase) -> None:
    await verify_schema(pg_database)


async def test_apply_twice_changes_nothing(pg_scratch_database: PgDatabase) -> None:
    db = pg_scratch_database
    with pytest.raises(SchemaDriftError) as caught:
        await verify_schema(db)
    assert caught.value.reason == "postgres_schema_drift"
    assert await apply_migrations(db) == tuple(m.version for m in load_migrations())

    async def ledger() -> list[Any]:
        async with db.connection() as connection:
            return await connection.fetch("SELECT * FROM ns_schema_migrations")

    before = await ledger()
    assert await apply_migrations(db) == ()
    assert await ledger() == before
    await verify_schema(db)


async def test_concurrent_apply_runs_each_migration_once(pg_scratch_database: PgDatabase) -> None:
    results = await asyncio.gather(*(apply_migrations(pg_scratch_database) for _ in range(5)))
    everything = tuple(m.version for m in load_migrations())
    assert sorted(results, reverse=True) == [everything, (), (), (), ()]


async def test_drift_is_refused(pg_scratch_database: PgDatabase) -> None:
    db = pg_scratch_database
    await apply_migrations(db)
    shipped = load_migrations()
    version = len(shipped) + 1
    newer = (*shipped, Migration(version, "next", "sum", 'CREATE TABLE "extra" ("id" text)', {}))

    async def refused() -> str:
        messages = []
        for step in (verify_schema, apply_migrations):
            with pytest.raises(SchemaDriftError) as caught:
                await step(db)
            assert caught.value.reason == "postgres_schema_drift"
            messages.append(str(caught.value))
        assert messages[0] == messages[1]
        return messages[0]

    # Pending: the newer build refuses to start until apply has run.
    with pytest.raises(SchemaDriftError, match="not applied"):
        await verify_schema(db, migrations=newer)
    assert await apply_migrations(db, migrations=newer) == (version,)
    # Unknown: this build does not ship that version.
    assert "does not know" in await refused()
    async with db.connection() as connection:
        await connection.execute("DELETE FROM ns_schema_migrations WHERE version = $1", version)
        await connection.execute("UPDATE ns_schema_migrations SET checksum = 'other'")
    assert "changed after" in await refused()


async def test_a_failing_migration_leaves_nothing_behind(pg_scratch_database: PgDatabase) -> None:
    db = pg_scratch_database
    shipped = load_migrations()
    sql = 'CREATE TABLE "extra" ("id" text); SELECT 1/0;'
    with pytest.raises(InvalidSchemaError):
        await apply_migrations(
            db, migrations=[*shipped, Migration(len(shipped) + 1, "broken", "sum", sql, {})]
        )
    async with db.connection() as connection:
        exists = await connection.fetchval(
            "SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = $1)", db.schema
        )
    assert exists is False


#: Replaces a guard with one of the same name that is enabled the same way.
_NO_CHANGE = (
    "DROP TRIGGER ns_audit_no_change ON audit;"
    " CREATE TRIGGER ns_audit_no_change {when} ON audit FOR EACH STATEMENT {condition}"
    " EXECUTE FUNCTION ns_audit_refuse_change();"
    " ALTER TABLE audit ENABLE ALWAYS TRIGGER ns_audit_no_change;"
)
_REFUSE = (
    "CREATE OR REPLACE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql"
    " AS $$ BEGIN RETURN NULL; END $$;"
)


@pytest.mark.parametrize(
    "change",
    [
        "ALTER TABLE audit DISABLE TRIGGER ns_audit_no_change",
        "ALTER TABLE audit ENABLE TRIGGER ns_audit_no_truncate",
        "DROP TRIGGER ns_audit_no_change ON audit",
        _NO_CHANGE.format(when="BEFORE DELETE", condition=""),
        _NO_CHANGE.format(when="AFTER UPDATE OR DELETE", condition=""),
        _NO_CHANGE.format(when="BEFORE UPDATE OF etag OR DELETE", condition=""),
        _NO_CHANGE.format(when="BEFORE UPDATE OR DELETE", condition="WHEN (false)"),
        _REFUSE.format(name="ns_audit_refuse_change"),
        _REFUSE.format(name="other")
        + _NO_CHANGE.format(when="BEFORE UPDATE OR DELETE", condition="").replace(
            "ns_audit_refuse_change", "other"
        ),
        "ALTER TABLE audit DROP CONSTRAINT audit_chain_id_sequence_key",
        "ALTER TABLE policy DROP CONSTRAINT policy_pkey",
        "ALTER TABLE policy DROP CONSTRAINT policy_doc_check, ALTER COLUMN doc TYPE json",
        "ALTER TABLE revocations DROP COLUMN expires_at",
        "DROP TABLE reports",
    ],
)
async def test_hand_made_changes_are_drift(pg_scratch_database: PgDatabase, change: str) -> None:
    await apply_migrations(pg_scratch_database)
    async with pg_scratch_database.connection() as connection:
        await connection.execute(change)
    with pytest.raises(SchemaDriftError) as caught:
        await verify_schema(pg_scratch_database)
    assert caught.value.reason == "postgres_schema_drift"


async def test_a_recreated_guard_is_not_drift(pg_scratch_database: PgDatabase) -> None:
    """The control of the cases above: the same statement with the migrated definition."""
    await apply_migrations(pg_scratch_database)
    async with pg_scratch_database.connection() as connection:
        await connection.execute(_NO_CHANGE.format(when="BEFORE UPDATE OR DELETE", condition=""))
    await verify_schema(pg_scratch_database)


async def test_missing_tables_have_the_drift_reason(pg_scratch_database: PgDatabase) -> None:
    with pytest.raises(SchemaDriftError):
        await PgCollection(pg_scratch_database, "policy").get({"customer_id": "a"}, "a")


async def test_apply_command(pg_scratch_database: PgDatabase) -> None:
    settings = pg_scratch_database.settings
    assert settings.password is not None
    env = {
        **os.environ,
        "NS_ENV": "local",
        "NS_POSTGRES_HOST": settings.host,
        "NS_POSTGRES_PORT": str(settings.port),
        "NS_POSTGRES_DATABASE": settings.database,
        "NS_POSTGRES_USER": settings.user,
        "NS_POSTGRES_SCHEMA": settings.db_schema,
        "NS_POSTGRES_AUTH": "password",
        "NS_POSTGRES_PASSWORD": settings.password.get_secret_value(),
    }
    outputs = []
    for _ in range(2):
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "neurosphere_adapters_postgres.schema", "--apply"],
            capture_output=True,
            text=True,
            env=env,
        )
        assert result.returncode == 0, result.stderr
        outputs.append(result.stdout.strip())
    assert outputs == [
        f"schema: applied {len(load_migrations())} migration(s)",
        "schema: up to date",
    ]


# --------------------------------------------------------------------------- failures


async def test_wrong_password_leaks_nothing(
    pg_settings: PostgresSettings, caplog: pytest.LogCaptureFixture
) -> None:
    wrong = pg_settings.model_copy(update={"password": SecretStr("ns-wrong-marker")})
    db = PgDatabase(wrong)
    caplog.set_level("DEBUG")
    with pytest.raises(ForbiddenError) as caught:
        async with db.connection():
            pytest.fail("connected with a wrong password")
    await db.close()
    text = f"{caught.value} {caught.value!r} {caught.value.detail} {caplog.text}"
    for part in ("ns-wrong-marker", pg_settings.host, str(pg_settings.port)):
        assert part not in text
    assert caught.value.__suppress_context__


async def test_a_slow_statement_is_transient(pg_settings: PostgresSettings) -> None:
    db = PgDatabase(pg_settings.model_copy(update={"statement_timeout_ms": 100}))
    with pytest.raises(DependencyTransientError) as caught:
        async with db.connection() as connection:
            await connection.execute("SELECT pg_sleep(5)")
    await db.close()
    assert caught.value.reason == "postgres_unavailable"


async def test_a_lost_connection_is_transient_and_the_pool_recovers(
    policy: PgCollection, pg_database: PgDatabase, customer: dict[str, str]
) -> None:
    with pytest.raises(DependencyTransientError) as caught:
        async with pg_database.connection() as connection:
            await connection.execute("SELECT pg_terminate_backend(pg_backend_pid())")
    assert caught.value.reason == "postgres_unavailable"
    assert await policy.get(customer, "a") is None


# --------------------------------------------------------------------------- sweeper


async def test_sweep_is_bounded_and_keeps_live_rows(
    pg_database: PgDatabase, expiring: PgCollection, customer: dict[str, str]
) -> None:
    customer_id = customer["customer_id"]
    for number in range(7):
        await expiring.insert(customer, {"id": f"old{number}", **customer}, ttl_seconds=60)
    await _expire(pg_database, expiring, customer)
    await expiring.insert(customer, {"id": "live", **customer}, ttl_seconds=3600)
    await expiring.insert(customer, {"id": "forever", **customer})

    sweeper = TtlSweeper(pg_database, batch_size=3)
    first = await sweeper.tick()
    assert set(first) == {t.name for t in declared_tables() if t.ttl}
    assert "audit" not in first
    assert first["notification_outbox"] == 3
    for _ in range(50):
        counts = await sweeper.tick()
        if not counts["notification_outbox"]:
            break
    assert await _raw_count(pg_database, "notification_outbox", customer_id) == 2


async def test_concurrent_sweepers_share_the_work(
    pg_database: PgDatabase, expiring: PgCollection, customer: dict[str, str]
) -> None:
    table = [expiring.table]
    while (await TtlSweeper(pg_database, tables=table).tick())["notification_outbox"]:
        continue
    for number in range(40):
        await expiring.insert(customer, {"id": f"old{number}", **customer}, ttl_seconds=60)
    await _expire(pg_database, expiring, customer)
    sweepers = [TtlSweeper(pg_database, tables=table, batch_size=10) for _ in range(4)]
    counts = await asyncio.gather(*(s.tick() for s in sweepers))
    deleted = sum(c["notification_outbox"] for c in counts)
    assert all(c["notification_outbox"] <= 10 for c in counts)
    left = await _raw_count(pg_database, "notification_outbox", customer["customer_id"])
    assert (deleted + left, deleted > 0) == (40, True)


async def test_sweeper_runs_in_the_background_until_stopped(
    pg_database: PgDatabase, expiring: PgCollection, customer: dict[str, str]
) -> None:
    sweeper = TtlSweeper(pg_database, interval_seconds=0.05)
    await expiring.insert(customer, {"id": "a", **customer}, ttl_seconds=60)
    await _expire(pg_database, expiring, customer)
    sweeper.start()
    sweeper.start()
    for _ in range(200):
        if not await _raw_count(pg_database, "notification_outbox", customer["customer_id"]):
            break
        await asyncio.sleep(0.05)
    assert not await _raw_count(pg_database, "notification_outbox", customer["customer_id"])
    await sweeper.stop()
    await sweeper.close()
    await expiring.insert(customer, {"id": "b", **customer}, ttl_seconds=60)
    await _expire(pg_database, expiring, customer)
    await asyncio.sleep(0.3)
    assert await _raw_count(pg_database, "notification_outbox", customer["customer_id"]) == 1


# --------------------------------------------------------------------------- document migrations


async def test_document_store_scans_and_replaces(pg_scratch_database: PgDatabase) -> None:
    db = pg_scratch_database
    await apply_migrations(db)
    rows = PgCollection(db, "notification_outbox")
    for number in range(7):
        customer = {"customer_id": f"c{number % 3}"}
        await rows.insert(customer, {"id": f"n{number}", **customer, "v": 1}, ttl_seconds=3600)
    gone = {"customer_id": "gone"}
    await rows.insert(gone, {"id": "x", **gone}, ttl_seconds=60)
    await _expire(db, rows, gone)

    store = PostgresDocumentStore(db, "notification_outbox", page_size=2)
    assert isinstance(store, DocumentStore)
    seen = []
    async for stored in store.iter_documents():
        assert not [key for key in stored.document if key.startswith("_")]
        seen.append(stored.document["id"])
        saved = await store.replace_document({**stored.document, "v": 2}, etag=stored.etag)
        assert re.fullmatch('"[0-9a-f]{32}"', saved.etag)
        assert saved.etag != stored.etag
        with pytest.raises(StaleVersionError):
            await store.replace_document({**stored.document, "v": 3}, etag=stored.etag)
    assert sorted(seen) == [f"n{n}" for n in range(7)]
    assert [s.document["v"] async for s in store.iter_documents()] == [2] * 7
    with pytest.raises(StaleVersionError):
        await store.replace_document({"id": "missing", "customer_id": "c0"}, etag="x")
    with pytest.raises(InvalidSchemaError):
        await store.replace_document({"id": "n1"}, etag="x")
    async with db.connection() as connection:
        kept = await connection.fetchval(
            "SELECT bool_and(expires_at > now()) FROM notification_outbox WHERE customer_id <> $1",
            "gone",
        )
    assert kept is True


async def test_document_store_refuses_audit(pg_database: PgDatabase) -> None:
    with pytest.raises(InvalidSchemaError) as caught:
        PostgresDocumentStore(pg_database, "audit")
    assert caught.value.reason == "append_only_container"


async def test_ledger_store_compare_and_swap(pg_database: PgDatabase) -> None:
    store = PostgresLedgerStore(pg_database)
    assert isinstance(store, LedgerStore)
    name = _unique("container")
    target = MigrationTarget.COSMOS_DOCUMENTS
    ledger = MigrationLedger(id=ledger_id(target, name), target=target, name=name)
    assert await store.read(ledger.id) is None
    with pytest.raises(StaleVersionError):
        await store.write(ledger, expected_etag="missing")
    created = await store.write(ledger, expected_etag=None)
    assert created.etag is not None
    assert await store.read(ledger.id) == created
    with pytest.raises(StaleVersionError) as caught:
        await store.write(ledger, expected_etag=None)
    assert type(caught.value) is StaleVersionError
    newer = created.model_copy(update={"current_version": 1})
    updated = await store.write(newer, expected_etag=created.etag)
    with pytest.raises(StaleVersionError):
        await store.write(newer, expected_etag=created.etag)
    assert await store.read(ledger.id) == updated
