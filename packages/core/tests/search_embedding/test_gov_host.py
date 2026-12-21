"""The endpoint host must belong to the deployment's cloud; Government never uses Commercial."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.search.embedding import (
    EmbeddingError,
    EmbeddingSettings,
    EndpointEmbeddingProvider,
    endpoint_problem,
    select_provider,
)


@pytest.mark.parametrize(
    ("cloud", "endpoint", "expected"),
    [
        ("commercial", "https://res1.openai.azure.com", None),
        ("commercial", "https://res1.openai.azure.com/", None),
        ("government", "https://res1.openai.azure.us", None),
        ("government", "https://res1.openai.azure.com", "embedding_endpoint_cloud_mismatch"),
        ("government", "https://evil.example", "embedding_endpoint_cloud_mismatch"),
        ("government", "https://res1.services.ai.azure.us", "embedding_endpoint_cloud_mismatch"),
        ("commercial", "https://res1.openai.azure.us", "embedding_endpoint_cloud_mismatch"),
        ("commercial", "https://evil.example", "embedding_endpoint_not_approved"),
        ("commercial", "https://openai.azure.com", "embedding_endpoint_not_approved"),
        ("commercial", "https://evilopenai.azure.com.example", "embedding_endpoint_not_approved"),
        ("commercial", "http://res1.openai.azure.com", "embedding_endpoint_invalid"),
        ("commercial", "https://user:pw@res1.openai.azure.com", "embedding_endpoint_invalid"),
        ("commercial", "https://res1.openai.azure.com:8443", "embedding_endpoint_invalid"),
        ("commercial", "https://res1.openai.azure.com/openai/v1", "embedding_endpoint_invalid"),
        ("commercial", None, "embedding_endpoint_missing"),
    ],
)
def test_endpoint_problem(cloud: str, endpoint: str | None, expected: str | None) -> None:
    assert endpoint_problem(cloud, endpoint) == expected


def test_constructor_refuses_a_foreign_host() -> None:
    cred: Any = object()
    with pytest.raises(EmbeddingError) as info:
        EndpointEmbeddingProvider(
            endpoint="https://res1.openai.azure.com",
            deployment="d",
            cloud="government",
            credential=cred,
            model_id="m",
            dimensions=4,
        )
    assert info.value.reason == "embedding_endpoint_cloud_mismatch"


def test_government_selection_never_falls_back_to_commercial() -> None:
    settings = EmbeddingSettings(
        provider="endpoint",
        endpoint="https://res1.openai.azure.com",
        deployment="d",
        region="usgovarizona",
    )
    decision = select_provider(settings, cloud="government", credential=object())  # type: ignore[arg-type]
    assert decision.reason == "embedding_endpoint_cloud_mismatch"
    assert not decision.provider.enabled


def test_government_standard_is_arizona_only() -> None:
    def pick(region: str, sku: str) -> str | None:
        settings = EmbeddingSettings(
            provider="endpoint",
            endpoint="https://res1.openai.azure.us",
            deployment="d",
            region=region,
            sku=sku,  # type: ignore[arg-type]
        )
        return select_provider(settings, cloud="government", credential=object()).reason  # type: ignore[arg-type]

    assert pick("usgovarizona", "Regional Standard") is None
    assert pick("usgovvirginia", "Regional Standard") == "embedding_capability_unavailable"
    assert pick("usgovvirginia", "Data Zone Standard") is None
