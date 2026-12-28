"""Providers: Disabled by default, Fixture deterministic, endpoint over stubbed HTTP only."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from neurosphere_core.search.embedding import (
    DisabledEmbeddingProvider,
    EmbeddingError,
    EmbeddingSettings,
    EndpointEmbeddingProvider,
    FixtureEmbeddingProvider,
    TaskText,
    select_provider,
)
from neurosphere_core.search.embedding.endpoint import API_VERSION


async def test_disabled_embeds_nothing() -> None:
    provider = DisabledEmbeddingProvider()
    assert provider.enabled is False
    with pytest.raises(EmbeddingError) as info:
        await provider.embed([TaskText("hello")], "task")
    assert info.value.reason == "embedding_disabled"


async def test_fixture_is_deterministic_and_unit_length() -> None:
    provider = FixtureEmbeddingProvider()
    a = await provider.embed([TaskText("invoice dispute handler")], "task")
    b = await FixtureEmbeddingProvider().embed([TaskText("invoice dispute handler")], "task")
    assert a.vectors == b.vectors
    assert a.space.model_id == "fixture-hash-embedding"
    norm = sum(x * x for x in a.vectors[0]) ** 0.5
    assert abs(norm - 1.0) < 1e-6


class _Cred:
    def __init__(self) -> None:
        self.scopes: list[str] = []

    async def get_token(self, *scopes: str) -> Any:
        self.scopes.extend(scopes)
        return type("T", (), {"token": "stub-token-value"})()


def _transport(dims: int, seen: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = json.loads(request.content)
        rows = [
            {"index": i, "embedding": [float(i + 1)] + [0.0] * (dims - 1)}
            for i in range(len(body["input"]))
        ][::-1]
        return httpx.Response(200, json={"data": rows})

    return httpx.MockTransport(handler)


def _provider(cloud: str, host: str, seen: list[httpx.Request], dims: int = 4) -> Any:
    return EndpointEmbeddingProvider(
        endpoint=f"https://{host}",
        deployment="emb1",
        cloud=cloud,  # type: ignore[arg-type]
        credential=_Cred(),
        model_id="text-embedding-3-small",
        dimensions=dims,
        transport=_transport(dims, seen),
    )


async def test_endpoint_route_scope_and_order() -> None:
    seen: list[httpx.Request] = []
    provider = _provider("commercial", "res1.openai.azure.com", seen)
    batch = await provider.embed([TaskText("a"), TaskText("b")], "task")
    assert [v[0] for v in batch.vectors] == [1.0, 2.0]  # reordered by index
    req = seen[0]
    assert req.url.path == "/openai/deployments/emb1/embeddings"
    assert req.url.params["api-version"] == API_VERSION
    assert req.headers["authorization"].startswith("Bearer ")


async def test_government_uses_government_scope() -> None:
    seen: list[httpx.Request] = []
    cred = _Cred()
    provider = EndpointEmbeddingProvider(
        endpoint="https://res1.openai.azure.us",
        deployment="emb1",
        cloud="government",
        credential=cred,
        model_id="text-embedding-3-small",
        dimensions=4,
        transport=_transport(4, seen),
    )
    await provider.embed([TaskText("a")], "task")
    assert cred.scopes == ["https://cognitiveservices.azure.us/.default"]


async def test_dimension_mismatch_is_model_mismatch() -> None:
    seen: list[httpx.Request] = []
    provider = _provider("commercial", "res1.openai.azure.com", seen, dims=4)
    provider._space = provider.space.__class__("text-embedding-3-small", 8, "1")
    with pytest.raises(EmbeddingError) as info:
        await provider.embed([TaskText("a")], "task")
    assert info.value.reason == "embedding_model_mismatch"


async def test_redirect_and_error_status_are_not_followed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://evil.example/x"})

    provider = EndpointEmbeddingProvider(
        endpoint="https://res1.openai.azure.com",
        deployment="emb1",
        cloud="commercial",
        credential=_Cred(),
        model_id="m",
        dimensions=4,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(EmbeddingError) as info:
        await provider.embed([TaskText("a")], "task")
    assert info.value.reason == "embedding_provider_error"
    assert "evil" not in str(info.value)


async def test_oversized_request_is_refused_before_any_call() -> None:
    seen: list[httpx.Request] = []
    provider = _provider("commercial", "res1.openai.azure.com", seen)
    with pytest.raises(EmbeddingError):
        await provider.embed([TaskText("x " * 20000)], "task")
    with pytest.raises(EmbeddingError):
        await provider.embed([TaskText("a")] * 2049, "task")
    assert seen == []


def test_default_settings_construct_nothing() -> None:
    decision = select_provider(EmbeddingSettings(), cloud="commercial")
    assert isinstance(decision.provider, DisabledEmbeddingProvider)
    assert decision.reason is None


def test_endpoint_without_verified_row_is_disabled_with_reason() -> None:
    settings = EmbeddingSettings(
        provider="endpoint",
        endpoint="https://res1.openai.azure.com",
        deployment="emb1",
        region="westeurope",
    )
    decision = select_provider(settings, cloud="commercial", credential=_Cred())
    assert decision.reason == "embedding_capability_unavailable"
    assert not decision.provider.enabled


def test_endpoint_with_verified_row_is_built() -> None:
    settings = EmbeddingSettings(
        provider="endpoint",
        endpoint="https://res1.openai.azure.com",
        deployment="emb1",
        region="eastus",
    )
    decision = select_provider(settings, cloud="commercial", credential=_Cred())
    assert decision.reason is None
    assert decision.provider.enabled
    assert decision.provider.space.dimensions == 1536


def test_large_model_row_differs_by_region() -> None:
    settings = EmbeddingSettings(
        provider="endpoint",
        endpoint="https://res1.openai.azure.com",
        deployment="emb1",
        region="westus",
        model="text-embedding-3-large",
    )
    # westus has the small model only; the large model is in westus3.
    assert select_provider(settings, cloud="commercial", credential=_Cred()).reason == (
        "embedding_capability_unavailable"
    )
