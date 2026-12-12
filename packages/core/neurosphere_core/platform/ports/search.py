"""Search ports: designated in place (``IndexSink`` resolves lazily, see ``_lazy``)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from neurosphere_core.platform.ports._lazy import lazy_getattr
from neurosphere_core.search.protocol import AuthorizedSearch

if TYPE_CHECKING:
    from neurosphere_core.search.indexer import IndexSink

LAZY: dict[str, str] = {"IndexSink": "neurosphere_core.search.indexer"}

__getattr__ = lazy_getattr(__name__, LAZY)

__all__ = ["AuthorizedSearch", "IndexSink"]
