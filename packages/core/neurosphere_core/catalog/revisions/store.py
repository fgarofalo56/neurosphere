"""Revision store protocol and the in-memory twin (tests, sandbox).

Append-only and idempotent by (entity id, entity version); every method takes the server-derived
``IdentityScope`` first. A revision of another customer, cloud or an unreachable domain is
invisible (``None`` or an empty page), never an error that reveals it exists. ``append`` of a
revision the scope may not write raises ``ForbiddenError`` (as ``ReviewQueue.enqueue`` does).

Listing is newest first (``entity_version`` descending), at most ``MAX_REVISION_PAGE_SIZE`` per
page; the opaque ``next_cursor`` is the last returned version and is only set when more remain.
"""

from __future__ import annotations

from typing import Final, Protocol, runtime_checkable

from neurosphere_contracts.catalog.v1.entity_revision import EntityRevision

from neurosphere_core.catalog.revisions.record import check_revision, plain
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError, ValidationIssue
from neurosphere_core.paging import Page
from neurosphere_core.scope import IdentityScope

__all__ = [
    "DEFAULT_REVISION_PAGE_SIZE",
    "MAX_REVISION_PAGE_SIZE",
    "InMemoryRevisionStore",
    "RevisionPage",
    "RevisionStore",
    "clamp_limit",
    "decode_cursor",
    "visible",
]

MAX_REVISION_PAGE_SIZE: Final = 100
DEFAULT_REVISION_PAGE_SIZE: Final = 50

RevisionPage = Page[EntityRevision]


@runtime_checkable
class RevisionStore(Protocol):
    """Append-only, scope-filtered store of ``EntityRevision`` records."""

    async def append(
        self, scope: IdentityScope, revision: EntityRevision
    ) -> tuple[EntityRevision, bool]:
        """Store ``revision``; ``(stored, True)``, or ``(existing, False)`` when the entity
        version already has one (never overwritten). Raises ``InvalidSchemaError`` for an
        incoherent record, ``ForbiddenError`` outside ``scope``, ``DependencyTransientError``
        when the backing store is unavailable."""
        ...

    async def list(
        self,
        scope: IdentityScope,
        entity_id: str,
        *,
        limit: int = DEFAULT_REVISION_PAGE_SIZE,
        cursor: str | None = None,
    ) -> RevisionPage:
        """Revisions of ``entity_id`` in scope, newest first; ``limit`` clamps to 1..100."""
        ...

    async def get(
        self, scope: IdentityScope, entity_id: str, version: int
    ) -> EntityRevision | None:
        """The revision, or None when missing or outside ``scope`` (same answer)."""
        ...


def visible(scope: IdentityScope, revision: EntityRevision) -> bool:
    return (
        plain(revision.cloud) == scope.cloud
        and plain(revision.customer_id) == scope.customer_id
        and plain(revision.domain_id) in scope.allowed_domains
    )


def clamp_limit(limit: int) -> int:
    return max(1, min(limit, MAX_REVISION_PAGE_SIZE))


def decode_cursor(cursor: str | None) -> int | None:
    """The version a page continues below; ``InvalidSchemaError`` for a malformed cursor."""
    if cursor is None:
        return None
    if cursor.isascii() and cursor.isdigit() and 0 < int(cursor) < 2**53:
        return int(cursor)
    detail = "cursor is not a revision cursor"
    raise InvalidSchemaError(
        detail, errors=[ValidationIssue("/cursor", detail)], reason="invalid_cursor"
    )


class InMemoryRevisionStore:
    """Process-local ``RevisionStore``. Not shared across processes."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, str, int], EntityRevision] = {}

    @staticmethod
    def _key(cloud: str, customer: str, entity_id: str, version: int) -> tuple[str, str, str, int]:
        return (cloud, customer, entity_id, version)

    async def append(
        self, scope: IdentityScope, revision: EntityRevision
    ) -> tuple[EntityRevision, bool]:
        check_revision(revision)
        if not visible(scope, revision):
            raise ForbiddenError("revision is outside the caller's scope")
        key = self._key(
            scope.cloud,
            scope.customer_id,
            plain(revision.entity_id),
            plain(revision.entity_version),
        )
        existing = self._rows.get(key)
        if existing is not None:
            return existing.model_copy(deep=True), False
        self._rows[key] = revision.model_copy(deep=True)
        return revision.model_copy(deep=True), True

    async def list(
        self,
        scope: IdentityScope,
        entity_id: str,
        *,
        limit: int = DEFAULT_REVISION_PAGE_SIZE,
        cursor: str | None = None,
    ) -> RevisionPage:
        bound = clamp_limit(limit)
        below = decode_cursor(cursor)
        found = sorted(
            (
                r
                for (cloud, customer, eid, version), r in self._rows.items()
                if cloud == scope.cloud
                and customer == scope.customer_id
                and eid == entity_id
                and visible(scope, r)
                and (below is None or version < below)
            ),
            key=lambda r: plain(r.entity_version),
            reverse=True,
        )
        page = found[:bound]
        more = len(found) > bound
        return RevisionPage(
            items=tuple(r.model_copy(deep=True) for r in page),
            next_cursor=str(plain(page[-1].entity_version)) if more and page else None,
        )

    async def get(
        self, scope: IdentityScope, entity_id: str, version: int
    ) -> EntityRevision | None:
        found = self._rows.get(self._key(scope.cloud, scope.customer_id, entity_id, version))
        if found is None or not visible(scope, found):
            return None
        return found.model_copy(deep=True)
