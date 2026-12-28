"""``CatalogReadView``: a bounded, read-only catalog view in the worker's derived scope (PRP-117).

Every answer is restricted to the config's ``domain_ids``: an entity in another domain is
indistinguishable from a missing one. There is no write path here.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final, cast

from neurosphere_core.catalog.protocol import CatalogEntity, CatalogRepository, EntityFilter
from neurosphere_core.paging import PageRequest

from neurosphere_workers.connector_runner.audit import ScopeSource
from neurosphere_workers.connector_runner.tenancy import TenancyGuard

__all__ = ["MAX_VIEW_ENTITIES", "ScopedCatalogView"]

MAX_VIEW_ENTITIES: Final = 500


def _domain_of(entity: CatalogEntity) -> str | None:
    raw: Any = getattr(entity, "domain_id", None)
    value = getattr(raw, "root", raw)
    return value if isinstance(value, str) else None


class ScopedCatalogView:
    def __init__(
        self, repository: CatalogRepository, scopes: ScopeSource, guard: TenancyGuard
    ) -> None:
        self._repo = repository
        self._scopes = scopes
        self._guard = guard

    async def get_entity(self, entity_id: str) -> CatalogEntity | None:
        try:
            self._guard.check_canonical_id(entity_id)
        except Exception:
            return None
        found = await self._repo.get_entity(await self._scopes.get(), entity_id)
        if found is None or _domain_of(found) not in self._guard.domain_ids:
            return None
        # A copy: a binding that edits what it read must not change the repository's object.
        return found.model_copy(deep=True)

    async def list_entities(
        self, *, entity_type: str, domain_ids: Sequence[str] | None = None, limit: int = 200
    ) -> Sequence[CatalogEntity]:
        wanted = [d for d in (domain_ids or self._guard.domain_ids) if d in self._guard.domain_ids]
        if not wanted:
            return ()
        flt = EntityFilter.model_validate({"entity_types": [entity_type], "domain_ids": wanted})
        size = max(1, min(limit, MAX_VIEW_ENTITIES))
        page = await self._repo.list_entities(
            await self._scopes.get(), flt, PageRequest(page_size=size)
        )
        items = cast("Sequence[CatalogEntity]", page.items)
        return tuple(item.model_copy(deep=True) for item in items)
