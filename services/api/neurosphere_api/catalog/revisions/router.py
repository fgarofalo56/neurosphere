"""Catalog version-history routes (PRP-76 item 2), mounted at ``/api/v1/catalog/versions``
(deprecated alias ``/catalog/versions``).

| Method | Path     | Permission    | Audit operation    |
|--------|----------|---------------|--------------------|
| GET    | ``""``   | ``data.read`` | ``catalog.versions`` |
| GET    | ``/diff``| ``data.read`` | ``catalog.versions`` |

Scope comes only from the server identity. The entity is loaded through the repository with the
caller's scope first: a missing and an out-of-scope entity answer the same 404
``entity_not_found``, so nothing leaks. No revision store configured answers 503
``revisions_unconfigured``. A legacy entity with no stored revision answers one synthesized
revision flagged ``reconstructed`` (never stored). The allowed-read audit record holds the entity's
domain and the result count, never the entity id.
"""

from __future__ import annotations

from itertools import pairwise
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Query
from neurosphere_contracts.catalog.v1.entity_revision import EntityRevision
from neurosphere_contracts.catalog.v1.entity_revision_diff import EntityRevisionDiff
from neurosphere_core.auth.scope import Permission
from neurosphere_core.catalog import CatalogEntity, CatalogRepository
from neurosphere_core.catalog.repo.documents import entity_domain
from neurosphere_core.catalog.revisions import (
    MAX_REVISION_PAGE_SIZE,
    RevisionStore,
    build_revision,
    diff_revisions,
)
from neurosphere_core.catalog.revisions.record import plain
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError, NotFoundError
from neurosphere_core.scope import IdentityScope

from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.catalog.dependencies import get_repository, get_revision_store
from neurosphere_api.catalog.revisions.models import (
    RevisionListResponse,
    RevisionRecordView,
    RevisionView,
)
from neurosphere_api.deprecation import register_with_alias
from neurosphere_api.routers import RouterRegistry

__all__ = ["ALIAS_PREFIX", "PREFIX", "build_router", "register"]

PREFIX = "/api/v1/catalog/versions"
#: Deprecated alias for one release, like every catalog route.
ALIAS_PREFIX = "/catalog/versions"

REVISIONS_UNCONFIGURED: Final = "revisions_unconfigured"
ENTITY_NOT_FOUND: Final = "entity_not_found"
REVISION_NOT_FOUND: Final = "revision_not_found"

VersionsAudit = Annotated[
    ReadAudit, Depends(audited_read(Permission.DATA_READ, "catalog.versions"))
]
Repository = Annotated[CatalogRepository, Depends(get_repository)]
Store = Annotated[RevisionStore | None, Depends(get_revision_store)]
EntityIdParam = Annotated[str, Query(min_length=1, max_length=512)]
LimitParam = Annotated[int, Query(ge=1, le=MAX_REVISION_PAGE_SIZE)]
CursorParam = Annotated[str | None, Query(max_length=64)]
VersionParam = Annotated[int, Query(ge=1, le=2**53 - 1)]

_LIST_DESCRIPTION: Final = (
    "Stored revisions of one entity, newest first, bounded and paged (limit 1 to 100). Each item "
    "wraps the immutable EntityRevision with `reconstructed`: true marks the single current-state "
    "revision synthesized for an entity written before revisions existed (never stored, no "
    "earlier version is invented). `gaps` lists entity versions with no stored revision, for "
    "example after a failed revision write. An entity outside the caller's scope is 404, the same "
    "answer as a missing one."
)
_DIFF_DESCRIPTION: Final = (
    "Field-level changes between two stored revisions of one entity (from < to), with added and "
    "removed capabilities and tags called out. Data scopes are reads/writes edges, not entity "
    "fields, so they are not part of the diff. A missing revision is 404 `revision_not_found`; "
    "from >= to is 422 `revision_range_invalid`."
)


def _require_store(store: RevisionStore | None) -> RevisionStore:
    if store is None:
        raise DependencyTransientError(
            "the revision store is not configured", reason=REVISIONS_UNCONFIGURED
        )
    return store


async def _load_entity(
    repository: CatalogRepository, scope: IdentityScope, entity_id: str
) -> CatalogEntity:
    entity = await repository.get_entity(scope, entity_id)
    if entity is None:
        raise NotFoundError("entity not found", reason=ENTITY_NOT_FOUND)
    return entity


def _domain(entity: CatalogEntity) -> str:
    return entity_domain(entity.model_dump(mode="json")) or ""


def _gaps(versions: list[int], current_version: int, *, first_page: bool) -> list[int]:
    """Missing versions: between consecutive stored ones, and newer than the newest stored one.

    ``versions`` is newest first. Versions older than the oldest stored one are not gaps (history
    starts where revisions were first written). The newest-side check only applies on the first
    page; a span that crosses a page boundary is reported by neither page.
    """
    missing: list[int] = []
    if first_page and versions and versions[0] < current_version:
        missing.extend(range(current_version, versions[0], -1))
    for newer, older in pairwise(versions):
        missing.extend(range(newer - 1, older, -1))
    return missing[:MAX_REVISION_PAGE_SIZE]


def _view(revision: EntityRevision, *, reconstructed: bool = False) -> RevisionView:
    record = RevisionRecordView.model_validate(revision.model_dump(mode="json"))
    return RevisionView(revision=record, reconstructed=reconstructed)


def _reconstruct(entity: CatalogEntity) -> EntityRevision:
    """The current entity as one revision; its own timestamp, no actor, nothing earlier."""
    stamp = plain(entity.updated_at)
    return build_revision(
        entity,
        operation="update",
        previous=None,
        recorded_by=None,
        recorded_at=stamp,
    )


def build_router() -> APIRouter:
    router = APIRouter(tags=["catalog"])

    @router.get(
        "",
        response_model=RevisionListResponse,
        summary="Revisions of a catalog entity",
        description=_LIST_DESCRIPTION,
    )
    async def list_versions(
        audit: VersionsAudit,
        repository: Repository,
        store: Store,
        entity_id: EntityIdParam,
        limit: LimitParam = 50,
        cursor: CursorParam = None,
    ) -> RevisionListResponse:
        revisions = _require_store(store)
        entity = await _load_entity(repository, audit.scope, entity_id)
        page = await revisions.list(audit.scope, entity_id, limit=limit, cursor=cursor)
        if not page.items and cursor is None:
            reconstructed = _reconstruct(entity)
            await audit.allowed([_domain(entity)], 1)
            return RevisionListResponse(items=[_view(reconstructed, reconstructed=True)])
        versions = [int(plain(r.entity_version)) for r in page.items]
        response = RevisionListResponse(
            items=[_view(r) for r in page.items],
            next_cursor=page.next_cursor,
            gaps=_gaps(versions, int(plain(entity.version)), first_page=cursor is None),
        )
        await audit.allowed([_domain(entity)], len(response.items))
        return response

    @router.get(
        "/diff",
        response_model=EntityRevisionDiff,
        summary="Diff between two revisions of a catalog entity",
        description=_DIFF_DESCRIPTION,
    )
    async def diff_versions(
        audit: VersionsAudit,
        repository: Repository,
        store: Store,
        entity_id: EntityIdParam,
        from_version: Annotated[VersionParam, Query(alias="from")],
        to_version: Annotated[VersionParam, Query(alias="to")],
    ) -> EntityRevisionDiff:
        revisions = _require_store(store)
        if from_version >= to_version:
            detail = "from must be lower than to"
            raise InvalidSchemaError(detail, reason="revision_range_invalid")
        entity = await _load_entity(repository, audit.scope, entity_id)
        older = await revisions.get(audit.scope, entity_id, from_version)
        newer = await revisions.get(audit.scope, entity_id, to_version)
        if older is None or newer is None:
            raise NotFoundError("revision not found", reason=REVISION_NOT_FOUND)
        result = diff_revisions(older, newer)
        await audit.allowed([_domain(entity)], len(result.changes))
        return result

    return router


def register(registry: RouterRegistry) -> None:
    register_with_alias(registry, build_router(), prefix=PREFIX, alias_prefix=ALIAS_PREFIX)
