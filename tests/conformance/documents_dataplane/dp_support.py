"""Loading and id helpers shared by the data-plane conformance suites (no ``__init__`` here)."""

from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

HERE = Path(__file__).resolve().parent
CORE_TESTS = HERE.parents[2] / "packages" / "core" / "tests"

#: Every family: ``<name>_checks.py`` in this directory, with a ``CHECKS`` table.
FAMILIES = (
    "ledger",
    "aggregates",
    "ingestion",
    "quarantine",
    "lifecycle_delete",
    "interaction",
    "capture_policy",
    "notification",
    "estate",
)


def load(name: str, path: Path) -> ModuleType:
    """Import one file under a unique name, once."""
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def checks_of(family: str) -> Any:
    return load(f"dp_{family}_checks", HERE / f"{family}_checks.py")


def customer() -> str:
    """A customer of one check's own, so the suites can share a schema."""
    return f"c{uuid.uuid4().hex[:12]}"


def names() -> list[tuple[str, str]]:
    return [(family, name) for family in FAMILIES for name in sorted(checks_of(family).CHECKS)]
