"""Catalog edge assertion API (PRP-76 item 3): ``POST /api/v1/catalog/edge-assertions`` (alias
``/catalog/edge-assertions``) records a declared ``owned_by``, ``reads`` or ``writes`` edge."""

from neurosphere_api.catalog.edges.router import ALIAS_PREFIX, PREFIX, build_router, register

__all__ = ["ALIAS_PREFIX", "PREFIX", "build_router", "register"]
