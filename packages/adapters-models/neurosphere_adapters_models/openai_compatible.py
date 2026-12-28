"""OpenAI-compatible chat completions for non-Azure targets (PRP-95 item 2).

``endpoint`` is the provider's base URL (for example ``https://host/v1``); the adapter posts to
``<endpoint>/chat/completions`` with a bearer token from the caller's token provider and no
vendor-specific header. The host must be exactly one of the operator-approved hosts, checked at
construction, and redirects are not followed. Request shape and sources:
``docs/reference/model-providers.md``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any, ClassVar

import httpx
from neurosphere_core.copilot.models.approved_endpoint import build_body, stream_chat_completions
from neurosphere_core.copilot.models.endpoints import AdapterConfig, Cloud, require_endpoint
from neurosphere_core.copilot.models.protocol import AdapterDescriptor, AdapterKind
from neurosphere_core.copilot.models.redaction import redact_request
from neurosphere_core.copilot.models.rest import TokenSource, provider_headers
from neurosphere_core.copilot.models.types import ModelEvent, ModelRequest
from neurosphere_core.errors import CapabilityUnavailableError, DependencyTransientError

__all__ = ["OpenAICompatibleAdapter"]


class OpenAICompatibleAdapter:
    """Streams chat completions from an operator-approved OpenAI-compatible endpoint."""

    kind: ClassVar[AdapterKind] = "openai_compatible"

    def __init__(
        self,
        config: AdapterConfig,
        *,
        cloud: Cloud,
        credential: TokenSource,
        platform: str,
        approved_hosts: Sequence[str],
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if config.kind != self.kind:
            raise CapabilityUnavailableError("wrong_adapter_kind", f"config is not {self.kind}")
        if not config.model_id:
            raise CapabilityUnavailableError("model_id_missing", "no model id configured")
        self._endpoint = require_endpoint(
            cloud,
            config.endpoint,
            kind=self.kind,
            platform=platform,
            approved_hosts=approved_hosts,
        )
        self._model = config.model_id
        self._scopes = self._scopes_for(config, cloud)
        self._credential = credential
        self._transport = transport
        self._descriptor = AdapterDescriptor(kind=self.kind, name=config.model_id)

    def _scopes_for(self, config: AdapterConfig, cloud: Cloud) -> tuple[str, ...]:
        return (config.oauth_scope,) if config.oauth_scope else ()

    @property
    def descriptor(self) -> AdapterDescriptor:
        return self._descriptor

    @property
    def url(self) -> str:
        return f"{self._endpoint}/chat/completions"

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        body: dict[str, Any] = {**build_body(redact_request(request)), "model": self._model}
        headers = await provider_headers(self._credential, *self._scopes)
        try:
            async for event in stream_chat_completions(
                self.url,
                body=body,
                headers=headers,
                transport=self._transport,
                strict_slots=True,
            ):
                yield event
        except httpx.HTTPError as exc:
            # ``from None``: transport errors can name the URL.
            raise DependencyTransientError(
                f"model endpoint transport error ({type(exc).__name__})",
                reason="model_unavailable",
            ) from None
