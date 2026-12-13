"""Customer isolation of the PostgreSQL catalog backend, below the engine.

The ``catalog`` table is partitioned on ``domain`` alone, so two customers (or clouds) that use
the same domain value share a partition. These tests give them exactly that and show that no
backend method crosses the line. The engine's own scope checks are not involved: documents are
written straight to the backend.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from neurosphere_adapters_postgres.collection import MAX_PARTITIONS
from neurosphere_adapters_postgres.foundation.catalog import PostgresDocBackend
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_core.catalog.repo.backend import (
    DocConflictError,
    DocPreconditionFailedError,
    DocType,
    Query,
    ScopeFilter,
)

pytestmark = pytest.mark.portable


def _doc(
    ref: str,
    *,
    customer: str,
    domain: str,
    doc_type: DocType = "entity",
    cloud: str = "commercial",
    marker: str = "original",
) -> dict[str, Any]:
    return {
        "id": f"{doc_type}:{ref}",
        "doc_type": doc_type,
        "ref": ref,
        "cloud": cloud,
        "customer_id": customer,
        "domain_id": domain,
        "domain": domain,
        "entity_type": "agent",
        "body": {"marker": marker},
    }


async def _refs(
    backend: PostgresDocBackend,
    customer: str,
    domains: tuple[str, ...] | None,
    *,
    cloud: str = "commercial",
    doc_type: DocType = "entity",
    **extra: Any,
) -> list[str]:
    rows = await backend.query(
        Query(doc_type, ScopeFilter(cloud, customer, domains), 1000, order="ref", **extra)
    )
    return [r["ref"] for r in rows]


@pytest.fixture
def world() -> tuple[str, str, str, str]:
    """Two customers and a domain value they share, plus a third customer who owns nothing."""
    tag = uuid.uuid4().hex[:8]
    return f"cust-a-{tag}", f"cust-b-{tag}", f"cust-c-{tag}", f"shared-{tag}"


async def test_two_customers_in_one_domain_never_see_each_other(
    pg_database: PgDatabase, world: tuple[str, str, str, str]
) -> None:
    a, b, c, shared = world
    backend = PostgresDocBackend(pg_database)
    for ref in ("a1", "a2"):
        await backend.insert(_doc(ref, customer=a, domain=shared))
    await backend.insert(_doc("b1", customer=b, domain=shared))
    await backend.insert(_doc("e1", customer=a, domain=shared, doc_type="edge"))

    for domains in (None, (shared,), (shared, "elsewhere")):
        assert await _refs(backend, a, domains) == ["a1", "a2"]
        assert await _refs(backend, b, domains) == ["b1"]
        assert await _refs(backend, c, domains) == []
    assert await _refs(backend, a, (shared,), doc_type="edge") == ["e1"]
    assert await _refs(backend, b, (shared,), doc_type="edge") == []
    # the same customer name in another cloud is another tenant
    assert await _refs(backend, a, (shared,), cloud="government") == []
    assert await _refs(backend, a, None, cloud="government") == []


async def test_filters_ordering_and_paging_stay_inside_the_customer(
    pg_database: PgDatabase, world: tuple[str, str, str, str]
) -> None:
    a, b, _, shared = world
    backend = PostgresDocBackend(pg_database)
    for i in range(4):
        await backend.insert(_doc(f"r{2 * i}", customer=a, domain=shared))
        await backend.insert(_doc(f"r{2 * i + 1}", customer=b, domain=shared))
    assert await _refs(backend, a, (shared,), after="r1") == ["r2", "r4", "r6"]
    assert await _refs(backend, b, None, after="r1") == ["r3", "r5", "r7"]
    rows = await backend.query(
        Query(
            "entity",
            ScopeFilter("commercial", a, (shared,)),
            10,
            any_of=(("ref", ("r1", "r2", "r3")),),
            either=(("ref", "r1"), ("ref", "r2")),
            order="ref",
            descending=True,
        )
    )
    assert [r["ref"] for r in rows] == ["r2"]  # r1 and r3 belong to b


async def test_domain_membership_is_bound_besides_the_partition(
    pg_database: PgDatabase, world: tuple[str, str, str, str]
) -> None:
    a, _, _, shared = world
    other = f"{shared}-2"
    backend = PostgresDocBackend(pg_database)
    await backend.insert(_doc("d1", customer=a, domain=shared))
    await backend.insert(_doc("d2", customer=a, domain=other))
    assert await _refs(backend, a, (shared,)) == ["d1"]
    assert await _refs(backend, a, (other,)) == ["d2"]
    assert await _refs(backend, a, (shared, other)) == ["d1", "d2"]
    assert await _refs(backend, a, (f"{shared}-none",)) == []
    assert await _refs(backend, a, ()) == []
    # more domains than one statement may name still stays inside the customer
    many = (*(f"{shared}-x{i}" for i in range(MAX_PARTITIONS + 5)), shared)
    assert await _refs(backend, a, many) == ["d1"]


async def test_replace_cannot_touch_another_customers_document(
    pg_database: PgDatabase, world: tuple[str, str, str, str]
) -> None:
    a, b, _, shared = world
    backend = PostgresDocBackend(pg_database)
    stored = await backend.insert(_doc("same-id", customer=a, domain=shared))
    # b writes a document with a's id in the shared partition, holding a's current etag
    intruder = _doc("same-id", customer=b, domain=shared, marker="intruder")
    with pytest.raises(DocPreconditionFailedError):
        await backend.replace(intruder, stored["_etag"])
    with pytest.raises(DocPreconditionFailedError):
        await backend.replace(
            _doc("same-id", customer=a, domain=shared, cloud="government"), stored["_etag"]
        )
    (row,) = await backend.query(Query("entity", ScopeFilter("commercial", a, (shared,)), 5))
    assert row["body"] == {"marker": "original"}
    assert row["_etag"] == stored["_etag"]
    assert await _refs(backend, b, (shared,)) == []
    # insert hits the same primary key: a conflict, never an overwrite
    with pytest.raises(DocConflictError):
        await backend.insert(intruder)
    (row,) = await backend.query(Query("entity", ScopeFilter("commercial", a, None), 5))
    assert row["body"] == {"marker": "original"}


async def test_replace_of_missing_and_stale_documents_is_a_precondition_failure(
    pg_database: PgDatabase, world: tuple[str, str, str, str]
) -> None:
    a, _, _, shared = world
    backend = PostgresDocBackend(pg_database)
    with pytest.raises(DocPreconditionFailedError):
        await backend.replace(_doc("ghost", customer=a, domain=shared), "any")
    first = await backend.insert(_doc("r", customer=a, domain=shared))
    with pytest.raises(DocConflictError):
        await backend.insert(_doc("r", customer=a, domain=shared))
    second = await backend.replace(
        _doc("r", customer=a, domain=shared, marker="two"), first["_etag"]
    )
    assert second["_etag"] != first["_etag"]
    with pytest.raises(DocPreconditionFailedError):
        await backend.replace(_doc("r", customer=a, domain=shared, marker="three"), first["_etag"])
    (row,) = await backend.query(Query("entity", ScopeFilter("commercial", a, (shared,)), 5))
    assert row["body"] == {"marker": "two"}
    assert row["_etag"] == second["_etag"]


async def test_hostile_values_find_nothing_and_change_nothing(
    pg_database: PgDatabase, world: tuple[str, str, str, str]
) -> None:
    a, _, _, shared = world
    backend = PostgresDocBackend(pg_database)
    await backend.insert(_doc("keep", customer=a, domain=shared))
    for hostile in ("' OR '1'='1", "x'); DROP TABLE catalog; --", '"}, {"a": "', "a\\b"):
        assert await _refs(backend, hostile, None) == []
        assert await _refs(backend, hostile, (hostile,)) == []
        assert await _refs(backend, a, (hostile,)) == []
        assert await _refs(backend, a, None, after=hostile) in ([], ["keep"])  # a plain comparison
        rows = await backend.query(
            Query("entity", ScopeFilter("commercial", a, (shared,)), 5, eq=(("ref", hostile),))
        )
        assert rows == []
    assert await _refs(backend, a, (shared,)) == ["keep"]
