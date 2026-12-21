"""``NS_EMBEDDING_*`` settings and provider selection with capability gating (PRP-135).

=====================================  ==========================================================
``NS_EMBEDDING_PROVIDER``              ``none`` (default): nothing is constructed and no call is
                                       made. ``fixture``: deterministic hash vectors, test and
                                       local use only. ``endpoint``: the operator-approved model
                                       deployment inside the deployment's own cloud.
``NS_EMBEDDING_ENDPOINT``              https URL, ``*.openai.azure.com`` (Commercial) or
                                       ``*.openai.azure.us`` (Government), no path, no credentials.
``NS_EMBEDDING_DEPLOYMENT``            deployment name of the embedding model.
``NS_EMBEDDING_MODEL``                 ``text-embedding-3-small`` (default) or ``-large``.
``NS_EMBEDDING_REGION``                region of the deployment, for the capability lookup.
``NS_EMBEDDING_SKU``                   ``Regional Standard`` (default) or ``Data Zone Standard``.
``NS_EMBEDDING_DIMENSIONS``            optional smaller output size (text-embedding-3 only).
``NS_EMBEDDING_MAX_ITEMS_PER_REFRESH`` default 2000 (decided GD-30).
``NS_EMBEDDING_MAX_ITEMS_PER_DAY``     default 20000 (decided GD-30).
``NS_EMBEDDING_TIMEOUT_MS``            vector leg budget for one query embedding (default 1500).
=====================================  ==========================================================

With the capability matrix row missing or unverified for the model, cloud, region and SKU, the
endpoint provider is not constructed: it reports disabled with ``embedding_capability_unavailable``
and search stays lexical. A Government deployment never falls back to a Commercial host.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Final, Literal

import httpx
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_core.capabilities import (
    CapabilityMatrix,
    CapabilityResult,
    DeploymentProfile,
    FeatureRequest,
    validate_profile,
)
from neurosphere_core.search.embedding.budget import (
    DEFAULT_MAX_ITEMS_PER_DAY,
    DEFAULT_MAX_ITEMS_PER_REFRESH,
)
from neurosphere_core.search.embedding.endpoint import (
    EndpointEmbeddingProvider,
    TokenCredential,
    endpoint_problem,
)
from neurosphere_core.search.embedding.models import EMBEDDING_CAPABILITY_UNAVAILABLE
from neurosphere_core.search.embedding.providers import (
    DisabledEmbeddingProvider,
    EmbeddingProvider,
    FixtureEmbeddingProvider,
)

__all__ = [
    "MODEL_DIMENSIONS",
    "EmbeddingSettings",
    "ProviderDecision",
    "embedding_capability",
    "select_provider",
]

MODEL_DIMENSIONS: Final = {"text-embedding-3-small": 1536, "text-embedding-3-large": 3072}
_FEATURE: Final = {
    "text-embedding-3-small": "model_text_embedding_3_small",
    "text-embedding-3-large": "model_text_embedding_3_large",
}


class EmbeddingSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NS_EMBEDDING_", frozen=True, extra="forbid")

    provider: Literal["none", "fixture", "endpoint"] = "none"
    endpoint: str | None = None
    deployment: str | None = None
    model: Literal["text-embedding-3-small", "text-embedding-3-large"] = "text-embedding-3-small"
    region: str | None = None
    sku: Literal["Regional Standard", "Data Zone Standard"] = "Regional Standard"
    dimensions: int | None = None
    max_items_per_refresh: int = DEFAULT_MAX_ITEMS_PER_REFRESH
    max_items_per_day: int = DEFAULT_MAX_ITEMS_PER_DAY
    timeout_ms: int = 1500

    @field_validator("endpoint", "deployment", "region", "dimensions", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("max_items_per_refresh", "max_items_per_day")
    @classmethod
    def _non_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("caps must not be negative")
        return value

    @field_validator("timeout_ms")
    @classmethod
    def _timeout(cls, value: int) -> int:
        if not 1 <= value <= 30000:
            raise ValueError("timeout_ms must be 1 to 30000")
        return value


@dataclass(frozen=True, slots=True)
class ProviderDecision:
    """The chosen provider and, when it is disabled, the closed reason (``None`` if just off)."""

    provider: EmbeddingProvider
    reason: str | None = None


def embedding_capability(
    cloud: str,
    region: str,
    *,
    model: str = "text-embedding-3-small",
    sku: str = "Regional Standard",
    matrix: CapabilityMatrix | None = None,
    today: date | None = None,
) -> CapabilityResult:
    """Resolve the matrix row for the embedding model in one cloud and region (same cloud only)."""
    profile = DeploymentProfile.model_validate(
        {
            "cloud": cloud,
            "regions": (region,),
            "hosting": "aks",
            "analytics": "fabric",
            "features": (FeatureRequest(service="foundry", feature=_FEATURE[model], sku=sku),),
        }
    )
    result = validate_profile(profile, matrix, today)
    return next(r for r in result.results if r.kind == "feature")


def select_provider(
    settings: EmbeddingSettings,
    *,
    cloud: Literal["commercial", "government"],
    credential: TokenCredential | None = None,
    matrix: CapabilityMatrix | None = None,
    today: date | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ProviderDecision:
    """Choose the provider. Anything not fully verified degrades to ``Disabled`` with a reason."""
    if settings.provider == "none":
        return ProviderDecision(DisabledEmbeddingProvider())
    if settings.provider == "fixture":
        return ProviderDecision(FixtureEmbeddingProvider())

    def off(reason: str) -> ProviderDecision:
        return ProviderDecision(DisabledEmbeddingProvider(reason), reason)

    problem = endpoint_problem(cloud, settings.endpoint)
    if problem is not None:
        return off(problem)
    if not settings.deployment:
        return off("embedding_deployment_missing")
    if not settings.region:
        return off("embedding_region_missing")
    try:
        capability = embedding_capability(
            cloud,
            settings.region,
            model=settings.model,
            sku=settings.sku,
            matrix=matrix,
            today=today,
        )
    except ValueError:
        return off("embedding_region_invalid")
    if capability.status != "supported":
        return off(EMBEDDING_CAPABILITY_UNAVAILABLE)
    if credential is None:
        return off("embedding_credential_missing")
    native = MODEL_DIMENSIONS[settings.model]
    if settings.dimensions is not None and not 1 <= settings.dimensions <= native:
        return off("embedding_dimensions_invalid")
    dims = settings.dimensions or native
    assert settings.endpoint is not None
    provider = EndpointEmbeddingProvider(
        endpoint=settings.endpoint,
        deployment=settings.deployment,
        cloud=cloud,
        credential=credential,
        model_id=settings.model,
        dimensions=dims,
        request_dimensions=settings.dimensions,
        timeout_seconds=max(1.0, settings.timeout_ms / 1000.0 * 4),
        transport=transport,
    )
    return ProviderDecision(provider)
