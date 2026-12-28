"""What "sanctioned" means for a known AI application (PRP-126 item 2, clarification 6).

An application is sanctioned when its id is on the customer's approved list, or when a catalog
entity carries it as an alias (``external_id`` or ``source_native_id`` under an Entra source id),
read through the catalog with the worker's own scope. Nothing is inferred from names.

A catalog read that fails is never read as "sanctioned": the resolver says the catalog check did
not run (``catalog_checked=False``) and the rule keeps the finding, marked accordingly.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, Protocol, runtime_checkable

from neurosphere_core.catalog.protocol import AliasKey
from neurosphere_core.detections.shadow_ai.codec import normalise_app_id

__all__ = [
    "MAX_APPROVED",
    "CatalogAppLookup",
    "CatalogAppMatch",
    "RepositoryAliasLookup",
    "SanctionedRead",
    "SanctionedResolver",
    "parse_approved",
]

logger = logging.getLogger(__name__)

MAX_APPROVED: Final = 200
#: Alias source ids under which a catalog entity may carry an Entra application id.
DEFAULT_ALIAS_SOURCES: Final = ("entra",)
_ALIAS_KINDS: Final[tuple[Literal["external_id", "source_native_id"], ...]] = (
    "external_id",
    "source_native_id",
)


def parse_approved(raw: object) -> frozenset[str]:
    """Approved application ids (comma separated GUIDs); ``ValueError`` on anything else."""
    if raw is None or raw == "":
        return frozenset()
    if not isinstance(raw, str):
        raise ValueError("approved apps must be a string")
    out: set[str] = set()
    for part in (p.strip() for p in raw.split(",")):
        if not part:
            continue
        app_id = normalise_app_id(part)
        if app_id is None:
            raise ValueError("approved apps must be application ids")
        out.add(app_id)
    if len(out) > MAX_APPROVED:
        raise ValueError("too many approved apps")
    return frozenset(out)


@dataclass(frozen=True, slots=True)
class CatalogAppMatch:
    ok: bool = True
    matched: frozenset[str] = frozenset()
    reason: str | None = None


@runtime_checkable
class CatalogAppLookup(Protocol):
    async def cataloged(self, app_ids: Sequence[str]) -> CatalogAppMatch: ...


@dataclass(frozen=True, slots=True)
class SanctionedRead:
    sanctioned: frozenset[str]
    #: False when the catalog was not consulted or its read failed (never "sanctioned").
    catalog_checked: bool
    reason: str | None = None


class SanctionedResolver:
    def __init__(self, approved: Iterable[str], catalog: CatalogAppLookup | None = None) -> None:
        self._approved = frozenset(a for a in (normalise_app_id(x) for x in approved) if a)
        self._catalog = catalog

    async def resolve(self, app_ids: Sequence[str]) -> SanctionedRead:
        wanted = [a for a in dict.fromkeys(app_ids) if a not in self._approved]
        approved = frozenset(a for a in app_ids if a in self._approved)
        if self._catalog is None:
            return SanctionedRead(approved, catalog_checked=False, reason="catalog_not_configured")
        if not wanted:
            return SanctionedRead(approved, catalog_checked=True)
        match = await self._catalog.cataloged(wanted)
        if not match.ok:
            return SanctionedRead(approved, catalog_checked=False, reason=match.reason)
        return SanctionedRead(approved | (match.matched & set(wanted)), catalog_checked=True)


class AliasResolver(Protocol):
    async def resolve_alias(self, scope: Any, key: AliasKey) -> str | None: ...

    async def get_entity(self, scope: Any, entity_id: str) -> Any: ...


class RepositoryAliasLookup:
    """Catalog alias lookup through ``CatalogRepository.resolve_alias`` with the worker scope."""

    def __init__(
        self,
        repository: AliasResolver,
        scope_provider: Callable[[], Awaitable[Any]],
        *,
        alias_sources: Sequence[str] = DEFAULT_ALIAS_SOURCES,
        max_apps: int = 100,
    ) -> None:
        self._repo = repository
        self._scope_provider = scope_provider
        self._sources = tuple(alias_sources)
        self._max = max_apps

    async def cataloged(self, app_ids: Sequence[str]) -> CatalogAppMatch:
        if len(app_ids) > self._max:
            return CatalogAppMatch(ok=False, reason="catalog_lookup_capped")
        matched: set[str] = set()
        try:
            scope = await self._scope_provider()
            for app_id in app_ids:
                for source in self._sources:
                    for kind in _ALIAS_KINDS:
                        key = AliasKey(alias_source_id=source, alias_kind=kind, alias_value=app_id)
                        entity_id = await self._repo.resolve_alias(scope, key)
                        if entity_id is None:
                            continue
                        # A draft (for example one a connector discovered) sanctions nothing.
                        entity = await self._repo.get_entity(scope, entity_id)
                        if entity is not None and entity.lifecycle_status == "active":
                            matched.add(app_id)
        except Exception as exc:
            logger.warning(
                "shadow-ai catalog lookup failed",
                extra={"event": "worker.shadow_ai_catalog_unreadable", "error": type(exc).__name__},
            )
            return CatalogAppMatch(ok=False, reason="catalog_read_failed")
        return CatalogAppMatch(matched=frozenset(matched))
