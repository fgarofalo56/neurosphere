"""The catalog conformance checks on PostgreSQL, for both partition key shapes.

Fixtures: ``tests/conformance/conftest.py``. Start the database with
``docker compose -f infra/compose/portable/postgres.yml up -d --wait``.
"""

from __future__ import annotations

import uuid

import pytest
from catalog_backend_support import SHAPES, check_graph_scope, helper
from neurosphere_adapters_postgres.foundation.catalog import PostgresCatalogRepository
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_core.catalog import CatalogRepository, PartitionKeyShape
from neurosphere_core.catalog.protocol import EdgeFilter, EntityFilter
from neurosphere_core.paging import PageRequest

pytestmark = pytest.mark.portable


def _ns() -> str:
    return f"t{uuid.uuid4().hex[:10]}"


@pytest.mark.parametrize("shape", SHAPES, ids=lambda s: s.value)
@pytest.mark.parametrize("name", list(helper.CHECKS))
async def test_postgres_conformance(
    pg_database: PgDatabase, name: str, shape: PartitionKeyShape
) -> None:
    repo = PostgresCatalogRepository(pg_database, shape)
    assert isinstance(repo, CatalogRepository)
    await helper.CHECKS[name](repo, _ns())


@pytest.mark.parametrize("shape", SHAPES, ids=lambda s: s.value)
async def test_postgres_graph_scope_has_no_cross_domain_edge(
    pg_database: PgDatabase, shape: PartitionKeyShape
) -> None:
    await check_graph_scope(PostgresCatalogRepository(pg_database, shape), _ns())


@pytest.mark.parametrize("shape", SHAPES, ids=lambda s: s.value)
async def test_paging_across_domains_loses_and_repeats_nothing(
    pg_database: PgDatabase, shape: PartitionKeyShape
) -> None:
    """The engine orders by ``ref`` (unique per type and customer) and continues strictly after
    the last one: every entity and every edge comes back exactly once, in order.
    """
    ns = _ns()
    repo = PostgresCatalogRepository(pg_database, shape)
    scope = helper.make_scope(ns, [helper.dom(ns, "a"), helper.dom(ns, "b"), helper.dom(ns, "c")])
    names = [f"n{i:02d}" for i in range(11)]
    for i, name in enumerate(names):
        await repo.create_entity(scope, helper.agent(ns, name, "abc"[i % 3]))
    for i in range(len(names) - 1):
        a, b = names[i], names[i + 1]
        await repo.put_edge(scope, helper.edge(ns, f"{a}-{b}", a, b, "abc"[i % 3]), None)

    seen: list[str] = []
    cursor: str | None = None
    while True:
        page = await repo.list_entities(
            scope, EntityFilter(), PageRequest(page_size=3, cursor=cursor)
        )
        seen += [e.id for e in page.items]
        cursor = page.next_cursor
        if cursor is None:
            break
    assert seen == sorted(f"commercial:{ns}:foundry:agent:{n}" for n in names)

    narrow = helper.make_scope(ns, [helper.dom(ns, "a")])
    edges: list[str] = []
    cursor = None
    while True:
        page = await repo.list_edges_by_domain(
            narrow, helper.dom(ns, "a"), EdgeFilter(), PageRequest(page_size=2, cursor=cursor)
        )
        edges += [e.id for e in page.items]
        cursor = page.next_cursor
        if cursor is None:
            break
    assert edges == sorted(set(edges))
    assert len(edges) == len([i for i in range(len(names) - 1) if i % 3 == 0])


async def test_non_ascii_text_round_trips(pg_database: PgDatabase) -> None:
    ns = _ns()
    repo = PostgresCatalogRepository(pg_database)
    scope = helper.make_scope(ns, [helper.dom(ns, "a")])
    created = await repo.create_entity(
        scope, helper.agent(ns, "uni", "a", display_name="Zoë 数据 ü")
    )
    got = await repo.get_entity(scope, created.id)
    assert got is not None
    assert got.display_name.root == "Zoë 数据 ü"  # type: ignore[union-attr]
