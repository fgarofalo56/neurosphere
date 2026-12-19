"""A small catalog world for the lineage export tests (synthetic ids only).

Domain ``a``: agents ``a1`` and ``a2``; assets ``orders`` (Unity ref ``main.sales.orders``),
``summary`` (``main.sales.summary``) and ``blob`` (a URL ref, no Unity form). Domain ``b``: agent
``b1`` and asset ``ledger`` (``main.fin.ledger``). Edges (domain ``a`` unless noted):
a1 reads orders (asserted), a1 writes summary (asserted), a2 reads orders (inferred),
a1 reads blob (asserted), b1 reads ledger (domain b, asserted).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from catalog_access.access_helpers import (  # pyright: ignore[reportMissingImports]
    NS,
    access_edge,
    agent,
    asset,
    make_scope,
)
from catalog_access.access_helpers import dom as _dom  # pyright: ignore[reportMissingImports]
from neurosphere_core.catalog.protocol import CatalogEdge
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.scope import IdentityScope

__all__ = ["DOMAIN_A", "DOMAIN_B", "NOW", "NS", "SCOPE_A", "SCOPE_AB", "World", "build"]

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)
DOMAIN_A = _dom(NS, "a")
DOMAIN_B = _dom(NS, "b")
SCOPE_A = make_scope(NS, [DOMAIN_A])
SCOPE_AB = make_scope(NS, [DOMAIN_A, DOMAIN_B])


class World:
    def __init__(self, repo: InMemoryCatalogRepository) -> None:
        self.repo = repo
        self.edges: dict[str, CatalogEdge] = {}


def _asserted(name: str, relation: str, who: str, what: str, domain: str) -> CatalogEdge:
    return access_edge(name, relation, who, what, domain, status="asserted")


async def build(scope: IdentityScope = SCOPE_AB, **assets: Any) -> World:
    repo = InMemoryCatalogRepository()
    world = World(repo)
    for name, domain in (("a1", "a"), ("a2", "a"), ("b1", "b")):
        await repo.create_entity(SCOPE_AB, agent(NS, name, domain))
    refs = {
        "orders": ("a", "Main.Sales.Orders"),
        "summary": ("a", "main.sales.summary"),
        "blob": ("a", "https://store.blob.core.windows.net/c/p"),
        "ledger": ("b", "main.fin.ledger"),
    }
    for name, (domain, ref) in refs.items():
        await repo.create_entity(SCOPE_AB, asset(name, domain, resource_ref=assets.get(name, ref)))
    for edge in (
        _asserted("r-a1-orders", "reads", "a1", "orders", "a"),
        _asserted("w-a1-summary", "writes", "a1", "summary", "a"),
        access_edge("r-a2-orders", "reads", "a2", "orders", "a"),
        _asserted("r-a1-blob", "reads", "a1", "blob", "a"),
        _asserted("r-b1-ledger", "reads", "b1", "ledger", "b"),
    ):
        world.edges[edge.id.rsplit(":", 1)[1]] = await repo.put_edge(SCOPE_AB, edge, None)
    return world
