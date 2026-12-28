"""Builders for hybrid-search tests: lexical store, vector index, embedding service (offline)."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from neurosphere_contracts.query.v1.budget import Budget
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope
from neurosphere_core.search import SearchRequest
from neurosphere_core.search.embedding import (
    EmbeddingBudget,
    EmbeddingService,
    FixtureEmbeddingProvider,
)
from neurosphere_core.search.fixture.index import SearchDocument, documents_from_catalog
from neurosphere_core.search.hybrid import HybridAuthorizedSearch
from neurosphere_core.search.indexer import FixtureSearchStore
from neurosphere_core.search.vector import InProcessCosineIndex, VectorIndexSink

CUSTOMER = "acme"


def cid(etype: str, local: str, customer: str = CUSTOMER, cloud: str = "commercial") -> str:
    return f"{cloud}:{customer}:cat:{etype}:{local}"


def make_scope(
    domains: Sequence[str], *, cloud: str = "commercial", customer: str = CUSTOMER
) -> IdentityScope:
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": cloud,
        "customer_id": customer,
        "principal": {
            "principal_id": f"{cloud}:{customer}:idp:person:p1",
            "principal_pseudonym": "p-0001",
            "principal_kind": "user",
        },
        "roles": [],
        "allowed_domains": list(domains),
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(b"x").hexdigest(),
    }
    return IdentityScope.model_validate(payload)


def agent(domain: str, local: str, text: str) -> dict[str, Any]:
    return {"id": cid("agent", local), "domain_id": cid("domain", domain), "name": text}


def domain_doc(domain: str) -> dict[str, Any]:
    return {"id": cid("domain", domain), "name": f"{domain} domain"}


def request(
    term: str,
    *,
    limit: int = 10,
    timeout_ms: int = 5000,
    mode: str | None = None,
) -> SearchRequest:
    return SearchRequest.model_validate(
        {
            "term": term,
            "budget": Budget(timeout_ms=timeout_ms, limit=limit, max_depth=0),
            "mode": mode,
        }
    )


class World:
    """A fixture lexical store and a cosine index fed from the same documents."""

    def __init__(
        self,
        entities: Iterable[Mapping[str, Any]],
        *,
        max_per_refresh: int = 2000,
        max_per_day: int = 20000,
    ) -> None:
        self.documents: list[SearchDocument] = documents_from_catalog(entities)
        self.provider = FixtureEmbeddingProvider()
        self.embedding = EmbeddingService(
            self.provider,
            EmbeddingBudget(max_per_refresh=max_per_refresh, max_per_day=max_per_day),
        )
        self.store = FixtureSearchStore(self.documents)
        self.index = InProcessCosineIndex(self.provider.space)
        self.sink = VectorIndexSink(self.embedding, self.index)

    async def build(self) -> World:
        self.sink.begin_refresh()
        await self.sink.upsert(self.documents)
        await self.sink.finish_refresh()
        return self

    def hybrid(self, *, default_mode: str = "hybrid") -> HybridAuthorizedSearch:
        return HybridAuthorizedSearch(
            self.store,
            self.index,
            self.embedding,
            default_mode=default_mode,  # type: ignore[arg-type]
        )
