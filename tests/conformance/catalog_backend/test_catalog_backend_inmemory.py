"""The catalog conformance checks on the in-memory twin (plain pytest, no database).

Same checks as ``test_catalog_backend_postgres.py``; if this passes and that one fails, the
difference is in the PostgreSQL backend.
"""

from __future__ import annotations

import uuid

import pytest
from catalog_backend_support import SHAPES, check_graph_scope, helper
from neurosphere_core.catalog import CatalogRepository, PartitionKeyShape
from neurosphere_core.catalog.repo import InMemoryCatalogRepository


@pytest.mark.parametrize("shape", SHAPES, ids=lambda s: s.value)
@pytest.mark.parametrize("name", list(helper.CHECKS))
async def test_inmemory_conformance(name: str, shape: PartitionKeyShape) -> None:
    repo = InMemoryCatalogRepository(shape)
    assert isinstance(repo, CatalogRepository)
    await helper.CHECKS[name](repo, f"t{uuid.uuid4().hex[:10]}")


@pytest.mark.parametrize("shape", SHAPES, ids=lambda s: s.value)
async def test_inmemory_graph_scope(shape: PartitionKeyShape) -> None:
    await check_graph_scope(InMemoryCatalogRepository(shape), f"t{uuid.uuid4().hex[:10]}")
