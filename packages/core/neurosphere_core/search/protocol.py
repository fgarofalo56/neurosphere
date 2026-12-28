"""The ``AuthorizedSearch`` protocol (PRP-03 clarification 10).

Search is authorized by construction: the caller passes the server-derived
``IdentityScope`` plus a structured request (a term string and allowlisted filters) and a
``Budget``. Raw query text produced by a model never reaches an implementation; the term is
only ever tokenized, never parsed or evaluated. Implementations must apply the scope before
ranking so out-of-scope documents cannot influence results or scores.

PRP-03 provides the in-process fixture implementation; PRP-10 provides the Azure AI Search one.
"""

from __future__ import annotations

from typing import Annotated, Literal, Protocol, runtime_checkable

from neurosphere_contracts.query.v1.budget import Budget
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr

CANONICAL_ID_PATTERN = (
    r"^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._/=-]+$"
)

CanonicalIdStr = Annotated[StrictStr, Field(max_length=512, pattern=CANONICAL_ID_PATTERN)]

SearchEntity = Literal[
    "person",
    "agent",
    "agent_version",
    "model_deployment",
    "grounding_source",
    "tool",
    "service",
    "domain",
    "owner",
    "policy",
    "recommendation",
    "run_reference",
    "grant",
    "mcp_server",
    "workload_identity",
]


class SearchFilters(BaseModel):
    """Allowlisted filters, combined with AND. They can only narrow the scope, never widen it."""

    model_config = ConfigDict(extra="forbid")

    entities: Annotated[list[SearchEntity] | None, Field(max_length=15)] = None
    domain_ids: Annotated[list[CanonicalIdStr] | None, Field(max_length=100)] = None


class SearchRequest(BaseModel):
    """A term string plus structured filters plus a mandatory budget."""

    model_config = ConfigDict(extra="forbid")

    term: Annotated[StrictStr, Field(max_length=256)]
    filters: SearchFilters = Field(default_factory=SearchFilters)
    budget: Budget
    mode: Literal["lexical", "hybrid"] | None = None
    """``None`` takes the deployment default (lexical unless hybrid search is composed).

    Hybrid ranking happens only when the deployment composed it (``NS_SEARCH_MODE=hybrid`` with a
    healthy embedding provider) and the request does not ask for ``lexical``. PRP-135."""


class SearchHit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: CanonicalIdStr
    score: StrictFloat
    lexical_score: StrictFloat | None = None
    """BM25 score of the lexical leg; ``None`` when that leg did not run or did not return it."""
    vector_score: StrictFloat | None = None
    """Cosine similarity of the vector leg; ``None`` when that leg did not run or return it."""


class SearchResult(BaseModel):
    """Ranked hits (best first) with an explicit partial-result flag."""

    model_config = ConfigDict(extra="forbid")

    hits: list[SearchHit]
    matched: Annotated[StrictInt, Field(ge=0)]
    """Candidates that matched before the result limit applied (scored ones on timeout)."""
    partial: bool
    """True when a budget stopped the result early; the caller must label it as partial."""
    partial_reason: Literal["limit", "timeout_ms"] | None = None
    ranking: Literal["lexical", "hybrid"] | None = None
    """Which ranking produced the order; ``None`` when no hybrid composition was involved."""
    signals_used: list[Literal["lexical", "embedding"]] = Field(default_factory=list)
    """The signals behind the order (empty when no hybrid composition was involved)."""
    fallback_reason: StrictStr | None = None
    """Why hybrid fell back to lexical (a closed code such as ``embedding_timeout``)."""


@runtime_checkable
class AuthorizedSearch(Protocol):
    """Scope-first search over catalog entity documents."""

    async def search(self, scope: IdentityScope, request: SearchRequest) -> SearchResult: ...
