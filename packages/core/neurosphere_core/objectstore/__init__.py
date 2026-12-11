"""Neutral object-store port and its in-memory implementation (PRP-88)."""

from __future__ import annotations

from neurosphere_core.objectstore.coerce import (
    ObjectStoreSource,
    as_object_store,
    underlying_error,
)
from neurosphere_core.objectstore.memory import InMemoryObjectStore
from neurosphere_core.objectstore.ports import ObjectInfo, ObjectStore

__all__ = [
    "InMemoryObjectStore",
    "ObjectInfo",
    "ObjectStore",
    "ObjectStoreSource",
    "as_object_store",
    "underlying_error",
]
