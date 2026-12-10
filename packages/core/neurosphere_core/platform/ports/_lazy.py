"""Lazy re-export helper.

A few designated Protocols live in modules whose package or module imports an Azure SDK at import
time (Protocol and Cosmos implementation share a module, or a package ``__init__`` pulls the
adapter). Re-exporting them eagerly would make ``neurosphere_core.platform.ports`` import the SDK,
so those names resolve on first attribute access instead. The names stay importable.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping
from typing import Any


def lazy_getattr(module_name: str, table: Mapping[str, str]) -> Callable[[str], Any]:
    """Return a module ``__getattr__`` resolving ``name`` from ``table[name]`` (a dotted module)."""

    def resolve(name: str) -> Any:
        source = table.get(name)
        if source is None:
            raise AttributeError(f"module {module_name!r} has no attribute {name!r}")
        return getattr(importlib.import_module(source), name)

    return resolve
