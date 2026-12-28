"""The scope rule of ``FixtureSearchIndex`` (PRP-135).

Kept identical to ``FixtureSearchIndex._in_scope`` (a parity test pins them together): the cloud
and customer must match, the document's domain must be allowed or the document itself granted for
read, and the request's entity and domain filters can only narrow.
"""

from __future__ import annotations

from collections.abc import Callable

from neurosphere_contracts.scope.v1.identity_scope import IdentityScope

from neurosphere_core.search.fixture.index import SearchDocument
from neurosphere_core.search.protocol import SearchRequest

__all__ = ["document_in_scope", "scope_matcher"]


def scope_matcher(scope: IdentityScope, request: SearchRequest) -> Callable[[SearchDocument], bool]:
    """A predicate for ``scope`` and ``request`` (the sets are built once, not per document)."""
    allowed = {d.root for d in scope.allowed_domains}
    granted = {g.resource_id.root for g in scope.allowed_resources if "read" in g.permissions}
    f = request.filters
    entities = set(f.entities) if f.entities is not None else None
    narrow = set(f.domain_ids) if f.domain_ids is not None else None
    cloud, customer = scope.cloud, scope.customer_id

    def matches(doc: SearchDocument) -> bool:
        if doc.cloud != cloud or doc.customer_id != customer:
            return False
        if doc.domain_id not in allowed and doc.id not in granted:
            return False
        if entities is not None and doc.entity not in entities:
            return False
        return not (narrow is not None and doc.domain_id not in narrow)

    return matches


def document_in_scope(doc: SearchDocument, scope: IdentityScope, request: SearchRequest) -> bool:
    return scope_matcher(scope, request)(doc)
