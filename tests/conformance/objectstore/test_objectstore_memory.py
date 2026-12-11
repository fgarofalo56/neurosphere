"""PRP-88 item 2: the shared ObjectStore checks run against the in-memory oracle.

A deliberately broken store (put_if_absent overwrites) proves the checks can fail.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_core.objectstore import InMemoryObjectStore

_CHECKS = Path(__file__).resolve().with_name("checks.py")


def _load_checks() -> ModuleType:
    name = "conformance_objectstore_checks"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()


class OverwritingStore(InMemoryObjectStore):
    """Broken twin: put_if_absent overwrites and claims it created the object."""

    async def put_if_absent(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> bool:
        await self.put(name, data, metadata=metadata)
        return True


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_memory_store_passes(name: str) -> None:
    await checks.CHECKS[name](InMemoryObjectStore)


@pytest.mark.parametrize(
    "name", ["first_write_wins_under_concurrency", "put_if_absent_keeps_existing"]
)
async def test_overwriting_twin_fails(name: str) -> None:
    with pytest.raises(AssertionError):
        await checks.CHECKS[name](OverwritingStore)


def test_checks_table_is_complete() -> None:
    assert set(checks.CHECKS) == {
        "first_write_wins_under_concurrency",
        "put_if_absent_keeps_existing",
        "put_overwrites",
        "get_missing_raises_not_found",
        "head_missing_is_none",
        "list_prefix_across_pages",
        "metadata_round_trip",
        "delete_is_idempotent",
        "customer_prefix_isolation",
    }
