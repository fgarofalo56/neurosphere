"""Embedding port, providers, budget and cache (PRP-135). Off by default."""

from neurosphere_core.search.embedding.budget import (
    DEFAULT_MAX_ITEMS_PER_DAY,
    DEFAULT_MAX_ITEMS_PER_REFRESH,
    BudgetCounter,
    EmbeddingBudget,
    RefreshAllowance,
)
from neurosphere_core.search.embedding.cache import EmbeddingCache, content_key
from neurosphere_core.search.embedding.endpoint import (
    EndpointEmbeddingProvider,
    TokenCredential,
    endpoint_problem,
    estimate_tokens,
)
from neurosphere_core.search.embedding.inputs import (
    CatalogText,
    DocsPassageText,
    EmbeddingInput,
    TaskText,
    purpose_of,
    require_inputs,
)
from neurosphere_core.search.embedding.models import (
    EMBEDDING_BUDGET_EXHAUSTED,
    EMBEDDING_CAPABILITY_UNAVAILABLE,
    EMBEDDING_DISABLED,
    EMBEDDING_MODEL_MISMATCH,
    EMBEDDING_PROVIDER_ERROR,
    EMBEDDING_TIMEOUT,
    EmbeddingBatch,
    EmbeddingError,
    EmbeddingInputRefused,
    EmbeddingSpace,
    Purpose,
    Vector,
)
from neurosphere_core.search.embedding.providers import (
    DisabledEmbeddingProvider,
    EmbeddingProvider,
    FixtureEmbeddingProvider,
)
from neurosphere_core.search.embedding.service import EmbeddingService, EmbedOutcome
from neurosphere_core.search.embedding.settings import (
    EmbeddingSettings,
    ProviderDecision,
    embedding_capability,
    select_provider,
)

__all__ = [
    "DEFAULT_MAX_ITEMS_PER_DAY",
    "DEFAULT_MAX_ITEMS_PER_REFRESH",
    "EMBEDDING_BUDGET_EXHAUSTED",
    "EMBEDDING_CAPABILITY_UNAVAILABLE",
    "EMBEDDING_DISABLED",
    "EMBEDDING_MODEL_MISMATCH",
    "EMBEDDING_PROVIDER_ERROR",
    "EMBEDDING_TIMEOUT",
    "BudgetCounter",
    "CatalogText",
    "DisabledEmbeddingProvider",
    "DocsPassageText",
    "EmbedOutcome",
    "EmbeddingBatch",
    "EmbeddingBudget",
    "EmbeddingCache",
    "EmbeddingError",
    "EmbeddingInput",
    "EmbeddingInputRefused",
    "EmbeddingProvider",
    "EmbeddingService",
    "EmbeddingSettings",
    "EmbeddingSpace",
    "EndpointEmbeddingProvider",
    "FixtureEmbeddingProvider",
    "ProviderDecision",
    "Purpose",
    "RefreshAllowance",
    "TaskText",
    "TokenCredential",
    "Vector",
    "content_key",
    "embedding_capability",
    "endpoint_problem",
    "estimate_tokens",
    "purpose_of",
    "require_inputs",
    "select_provider",
]
