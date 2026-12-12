"""The suite must be able to fail: a backend that ignores ``if_match`` is caught."""

from __future__ import annotations

import uuid

import pytest
from catalog_backend_support import SHAPES, broken_repository, helper
from neurosphere_core.catalog import PartitionKeyShape


@pytest.mark.parametrize("shape", SHAPES, ids=lambda s: s.value)
async def test_stale_etag_check_fails_on_backend_that_ignores_if_match(
    shape: PartitionKeyShape,
) -> None:
    with pytest.raises(AssertionError):
        await helper.CHECKS["stale_etag"](broken_repository(shape), f"t{uuid.uuid4().hex[:10]}")
