"""Shared pieces of the ``catalog_backend`` conformance suite (PRP-89 item 2).

* ``helper``: ``packages/core/tests/catalog/repo_conformance.py`` loaded by file path, never copied.
* ``BrokenIfMatchBackend``: the deliberately broken implementation. It ignores ``if_match``, so
  ``check_stale_etag`` must fail on it.
* ``check_graph_scope``: the graph scope rules of ``test_graph_scope.py`` (an out-of-scope
  intermediate cuts the path; no edge or node crosses a domain the caller cannot see), written
  against any repository, so the in-memory twin and PostgreSQL run the same assertions.

Suites select their backend by file name: ``test_*_postgres.py`` is run by
``scripts/portable/run_conformance.py --backend postgres``.
"""

from __future__ import annotations

import asyncio
import copy
import importlib.util
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from neurosphere_contracts.query.v1.budget import Budget
from neurosphere_core.catalog import CatalogRepository, ImpactRequest, PartitionKeyShape
from neurosphere_core.catalog.graph import RepositoryGraphQuery
from neurosphere_core.catalog.protocol import NeighborsRequest
from neurosphere_core.catalog.repo.backend import Query
from neurosphere_core.catalog.repo.engine import CatalogEngine
from neurosphere_core.catalog.repo.memory import InMemoryBackend

__all__ = [
    "SHAPES",
    "BrokenIfMatchBackend",
    "broken_repository",
    "check_graph_scope",
    "helper",
]

_HELPER = Path(__file__).resolve().parents[3] / "packages/core/tests/catalog/repo_conformance.py"
SHAPES = [PartitionKeyShape.FLAT_DOMAIN, PartitionKeyShape.TENANT_DOMAIN_SHARD]


def _load_helper() -> ModuleType:
    spec = importlib.util.spec_from_file_location("catalog_backend_repo_conformance", _HELPER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


helper = _load_helper()


class BrokenIfMatchBackend(InMemoryBackend):
    """Replaces whatever is stored, ignoring ``if_match``, and yields between read and write the
    way a real store does, so two concurrent writers both get through.
    """

    async def query(self, query: Query) -> Any:
        rows = await super().query(query)
        await asyncio.sleep(0)
        return rows

    async def replace(self, doc: dict[str, Any], if_match: str) -> dict[str, Any]:
        self._docs[self._key(doc)] = self._stamp(copy.deepcopy(doc))
        return copy.deepcopy(self._docs[self._key(doc)])


def broken_repository(shape: PartitionKeyShape) -> CatalogEngine:
    return CatalogEngine(BrokenIfMatchBackend(shape), shape)


# ----------------------------------------------------------------------------- graph scope


class _NoSearch:
    """The graph checks below never rank through search."""

    async def search(self, scope: object, request: object) -> object:
        raise AssertionError("search is not part of this check")


def _graph(repo: CatalogRepository) -> RepositoryGraphQuery:
    return RepositoryGraphQuery(
        repo,
        _NoSearch(),  # type: ignore[arg-type]
        clock=lambda: 0.0,
        now=lambda: datetime(2026, 10, 17, 12, 0, tzinfo=UTC),
    )


def _node(ns: str, name: str) -> str:
    return f"commercial:{ns}:foundry:agent:{name}"


def _budget() -> Budget:
    return Budget.model_validate({"timeout_ms": 5000, "limit": 100, "max_depth": 5})


async def check_graph_scope(repo: CatalogRepository, ns: str) -> None:
    """No path, node or edge reaches across a domain the caller may not see."""
    scope_a = helper.make_scope(ns, [helper.dom(ns, "a")])
    scope_b = helper.make_scope(ns, [helper.dom(ns, "b")])
    scope_ab = helper.make_scope(ns, [helper.dom(ns, "a"), helper.dom(ns, "b")])
    await repo.create_entity(scope_a, helper.agent(ns, "a1", "a"))
    await repo.create_entity(scope_b, helper.agent(ns, "x", "b"))
    await repo.create_entity(scope_a, helper.agent(ns, "b1", "a"))
    await repo.put_edge(scope_ab, helper.edge(ns, "a1-x", "a1", "x", "a"), None)
    await repo.put_edge(scope_ab, helper.edge(ns, "x-b1", "x", "b1", "a"), None)
    graph = _graph(repo)

    request = ImpactRequest(node_id=_node(ns, "a1"), budget=_budget())
    narrow = await graph.impact_paths(scope_a, request)
    assert [n.id for n in narrow.nodes] == [_node(ns, "a1")]
    assert narrow.edges == []
    assert narrow.paths == []

    wide = await graph.impact_paths(scope_ab, request)
    assert [p.node_ids for p in wide.paths][-1] == [
        _node(ns, "a1"),
        _node(ns, "x"),
        _node(ns, "b1"),
    ]

    # a root outside the scope yields nothing at all
    assert await graph.get(scope_b, _node(ns, "a1")) is None
    request_b = NeighborsRequest.model_validate({"node_id": _node(ns, "a1"), "budget": _budget()})
    empty = await graph.neighbors(scope_b, request_b)
    assert empty.nodes == [] and empty.edges == [] and empty.truncated is False

    # the same names under another customer are a different, invisible graph
    other = helper.make_scope(f"{ns}x", [helper.dom(f"{ns}x", "a")])
    assert await graph.get(other, _node(ns, "a1")) is None
