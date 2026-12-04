"""Immutable entity revisions: record helpers, store (memory, Cosmos), diff and SemVer check.

PRP-76. The stored record is the contract's ``EntityRevision``; the stored container is
``catalog_revisions``. Nothing here is exposed by a route; the API layer wraps these.
"""

from neurosphere_core.catalog.revisions.cosmos import CosmosRevisionStore
from neurosphere_core.catalog.revisions.diff import MAX_DIFF_CHANGES, diff_revisions
from neurosphere_core.catalog.revisions.record import (
    SERVER_OWNED_FIELDS,
    body_digest,
    build_revision,
    check_revision,
)
from neurosphere_core.catalog.revisions.semver import is_semver
from neurosphere_core.catalog.revisions.store import (
    MAX_REVISION_PAGE_SIZE,
    InMemoryRevisionStore,
    RevisionPage,
    RevisionStore,
)

__all__ = [
    "MAX_DIFF_CHANGES",
    "MAX_REVISION_PAGE_SIZE",
    "SERVER_OWNED_FIELDS",
    "CosmosRevisionStore",
    "InMemoryRevisionStore",
    "RevisionPage",
    "RevisionStore",
    "body_digest",
    "build_revision",
    "check_revision",
    "diff_revisions",
    "is_semver",
]
