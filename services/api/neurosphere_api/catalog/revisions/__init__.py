"""Catalog version history API (PRP-76 item 2): revisions of an entity and a two-version diff.

``GET /api/v1/catalog/versions`` and ``GET /api/v1/catalog/versions/diff`` (alias ``/catalog/...``).
The history is a query, not a sub-path of an entity, because ``/entities/{entity_id:path}``
swallows any longer path.
"""

from neurosphere_api.catalog.revisions.router import ALIAS_PREFIX, PREFIX, build_router, register

__all__ = ["ALIAS_PREFIX", "PREFIX", "build_router", "register"]
