"""Who could access (PRP-119 item 4): ``POST /api/v1/catalog/access/could``."""

from neurosphere_api.catalog.access.could.router import ALIAS_PREFIX, PREFIX, build_router, register

__all__ = ["ALIAS_PREFIX", "PREFIX", "build_router", "register"]
