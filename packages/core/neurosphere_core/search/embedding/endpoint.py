"""Endpoint-backed embedding provider for an operator-approved deployment (PRP-135).

Route, versions and scopes come from the verified facts (docs/runbooks/semantic-search.md):
``POST {endpoint}/openai/deployments/{deployment}/embeddings?api-version=2024-10-21`` with an Entra
bearer token (managed identity; there is no key field). The host must belong to the deployment's
own cloud: ``*.openai.azure.com`` in Commercial, ``*.openai.azure.us`` in Government. A Government
deployment never accepts or falls back to a Commercial host. Redirects are not followed. The
``/openai/v1`` route is not used. Nothing here logs or echoes input text, vectors, tokens or
response bodies.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, Final, Literal, Protocol
from urllib.parse import urlsplit

import httpx

from neurosphere_core.search.embedding.inputs import EmbeddingInput, require_inputs
from neurosphere_core.search.embedding.models import (
    EMBEDDING_MODEL_MISMATCH,
    EMBEDDING_PROVIDER_ERROR,
    EMBEDDING_TIMEOUT,
    EmbeddingBatch,
    EmbeddingError,
    EmbeddingSpace,
    Purpose,
    Vector,
)

__all__ = [
    "API_VERSION",
    "MAX_BATCH_INPUTS",
    "MAX_BATCH_TOKENS",
    "MAX_INPUT_TOKENS",
    "EndpointEmbeddingProvider",
    "TokenCredential",
    "endpoint_problem",
    "estimate_tokens",
    "token_scope",
]

API_VERSION: Final = "2024-10-21"
MAX_BATCH_INPUTS: Final = 2048
MAX_INPUT_TOKENS: Final = 8192
MAX_BATCH_TOKENS: Final = 300_000
_SUFFIX: Final = {"commercial": ".openai.azure.com", "government": ".openai.azure.us"}
_SCOPE: Final = {
    "commercial": "https://cognitiveservices.azure.com/.default",
    "government": "https://cognitiveservices.azure.us/.default",
}
Cloud = Literal["commercial", "government"]


class TokenCredential(Protocol):
    """Managed-identity credential shape (the Azure ``AsyncTokenCredential`` satisfies it)."""

    async def get_token(self, *scopes: str) -> Any: ...


def estimate_tokens(text: str) -> int:
    """A deliberately high token estimate (one token per three UTF-8 bytes)."""
    return max(1, math.ceil(len(text.encode("utf-8")) / 3))


def token_scope(cloud: Cloud) -> str:
    return _SCOPE[cloud]


def endpoint_problem(cloud: str, endpoint: str | None) -> str | None:
    """A closed reason code when ``endpoint`` may not be used in ``cloud``, else ``None``."""
    if cloud not in _SUFFIX:
        return "embedding_endpoint_invalid"
    if not endpoint:
        return "embedding_endpoint_missing"
    try:
        parts = urlsplit(endpoint)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return "embedding_endpoint_invalid"
    if parts.scheme != "https" or not host or parts.username or parts.password:
        return "embedding_endpoint_invalid"
    if port not in (None, 443) or parts.path not in ("", "/") or parts.query or parts.fragment:
        return "embedding_endpoint_invalid"
    other = _SUFFIX["commercial" if cloud == "government" else "government"]
    suffix = _SUFFIX[cloud]
    if host.endswith(other) or (cloud == "government" and not host.endswith(suffix)):
        return "embedding_endpoint_cloud_mismatch"
    if not host.endswith(suffix) or len(host) <= len(suffix):
        return "embedding_endpoint_not_approved"
    return None


def _token_text(token: Any) -> str:
    value = getattr(token, "token", token)
    getter = getattr(value, "get_secret_value", None)
    return str(getter() if callable(getter) else value)


class EndpointEmbeddingProvider:
    """Calls the operator-approved embedding deployment inside the deployment's cloud."""

    def __init__(
        self,
        *,
        endpoint: str,
        deployment: str,
        cloud: Cloud,
        credential: TokenCredential,
        model_id: str,
        dimensions: int,
        version: str = "1",
        request_dimensions: int | None = None,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        problem = endpoint_problem(cloud, endpoint)
        if problem is not None:
            raise EmbeddingError(problem, "the embedding endpoint is not allowed")
        self._endpoint = endpoint.rstrip("/")
        self._deployment = deployment
        self._cloud: Cloud = cloud
        self._credential = credential
        self._space = EmbeddingSpace(model_id, dimensions, version)
        self._request_dimensions = request_dimensions
        self._timeout = timeout_seconds
        self._transport = transport

    @property
    def name(self) -> str:
        return "endpoint"

    @property
    def enabled(self) -> bool:
        return True

    @property
    def space(self) -> EmbeddingSpace:
        return self._space

    @property
    def url(self) -> str:
        return (
            f"{self._endpoint}/openai/deployments/{self._deployment}/embeddings"
            f"?api-version={API_VERSION}"
        )

    async def embed(self, texts: Sequence[EmbeddingInput], purpose: Purpose) -> EmbeddingBatch:
        require_inputs(texts, purpose)
        if not texts:
            return EmbeddingBatch(self._space, ())
        if len(texts) > MAX_BATCH_INPUTS:
            raise EmbeddingError("embedding_batch_too_large", "too many inputs in one request")
        sizes = [estimate_tokens(t.text) for t in texts]
        if max(sizes) > MAX_INPUT_TOKENS or sum(sizes) > MAX_BATCH_TOKENS:
            raise EmbeddingError("embedding_batch_too_large", "request exceeds the token limits")
        # Checked again before every call, not only at construction.
        problem = endpoint_problem(self._cloud, self._endpoint)
        if problem is not None:
            raise EmbeddingError(problem, "the embedding endpoint is not allowed")
        try:
            token = await self._credential.get_token(_SCOPE[self._cloud])
        except Exception:
            raise EmbeddingError(EMBEDDING_PROVIDER_ERROR, "token acquisition failed") from None
        body: dict[str, Any] = {"input": [t.text for t in texts], "encoding_format": "float"}
        if self._request_dimensions is not None:
            body["dimensions"] = self._request_dimensions
        headers = {
            "Authorization": f"Bearer {_token_text(token)}",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout, follow_redirects=False
            ) as client:
                response = await client.post(self.url, json=body, headers=headers)
        except httpx.TimeoutException:
            raise EmbeddingError(EMBEDDING_TIMEOUT, "embedding request timed out") from None
        except httpx.HTTPError:
            raise EmbeddingError(EMBEDDING_PROVIDER_ERROR, "embedding request failed") from None
        if response.status_code != 200:  # includes redirects, which are never followed
            raise EmbeddingError(
                EMBEDDING_PROVIDER_ERROR,
                f"embedding request rejected (HTTP {response.status_code})",
            )
        return EmbeddingBatch(self._space, self._parse(response, len(texts)))

    def _parse(self, response: httpx.Response, count: int) -> tuple[Vector, ...]:
        try:
            data = response.json()["data"]
            ordered = sorted(data, key=lambda row: int(row["index"]))
            vectors = tuple(tuple(float(x) for x in row["embedding"]) for row in ordered)
        except (ValueError, KeyError, TypeError):
            raise EmbeddingError(
                EMBEDDING_PROVIDER_ERROR, "unreadable embedding response"
            ) from None
        if len(vectors) != count:
            raise EmbeddingError(EMBEDDING_PROVIDER_ERROR, "embedding count mismatch")
        if any(len(v) != self._space.dimensions for v in vectors):
            raise EmbeddingError(EMBEDDING_MODEL_MISMATCH, "embedding dimension mismatch")
        return vectors
