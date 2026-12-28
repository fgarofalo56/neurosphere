"""Conformance of the ``openai_compatible`` kind, and proof the suite can fail (PRP-95 item 2)."""

from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from neurosphere_adapters_models.openai_compatible import OpenAICompatibleAdapter
from neurosphere_core.copilot.models.approved_endpoint import build_body, stream_chat_completions
from neurosphere_core.copilot.models.rest import provider_headers
from neurosphere_core.copilot.models.types import ModelEvent, ModelRequest, ToolSpec
from neurosphere_core.errors import DependencyTransientError

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model_support import CompatibleHarness, checks, config, recording, sse


@pytest.mark.parametrize("name", checks.CHECKS)
async def test_conformance(name: str) -> None:
    await checks.CHECKS[name](CompatibleHarness("openai_compatible"))


@pytest.mark.parametrize("scenario", ["text_answer", "tool_call", "action_suggestion"])
async def test_request_matches_the_recording_with_no_azure_header(scenario: str) -> None:
    harness = CompatibleHarness("openai_compatible")
    adapter, sent = harness.adapter(scenario)
    request = checks.load_conversation(scenario).request
    assert [e async for e in adapter.stream(request)]
    assert sent[0] == recording(scenario, "openai_compatible")["request_body"]
    wire = harness.requests[0]
    assert str(wire.url) == "https://models.example.internal/v1/chat/completions"
    assert wire.headers["authorization"] == f"Bearer {harness.tokens.value}"
    assert not [h for h in wire.headers if h.lower().startswith("x-ms-")]
    assert harness.tokens.scopes == [()]


async def test_redirect_is_not_followed() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(307, headers={"location": "https://elsewhere.example/v1"})

    adapter = CompatibleHarness("openai_compatible").build(httpx.MockTransport(handler))
    request = checks.load_conversation("text_answer").request
    with pytest.raises(DependencyTransientError):
        _ = [e async for e in adapter.stream(request)]
    assert len(seen) == 1


async def test_transport_error_names_no_url() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    adapter = CompatibleHarness("openai_compatible").build(httpx.MockTransport(handler))
    request = checks.load_conversation("text_answer").request
    with pytest.raises(DependencyTransientError) as info:
        _ = [e async for e in adapter.stream(request)]
    assert "models.example.internal" not in str(info.value)
    assert info.value.__suppress_context__


async def test_two_calls_without_an_index_are_refused_not_merged() -> None:
    def part(call_id: str) -> dict[str, Any]:
        call = {"id": call_id, "function": {"name": "catalog_search", "arguments": ""}}
        return {"choices": [{"delta": {"tool_calls": [call]}}]}

    content = sse([part("a"), part("b"), "[DONE]"])
    adapter = CompatibleHarness("openai_compatible").build(
        httpx.MockTransport(lambda _r: httpx.Response(200, content=content))
    )
    request = checks.load_conversation("tool_call").request
    with pytest.raises(DependencyTransientError, match="share one index"):
        _ = [e async for e in adapter.stream(request)]


class _ExtraTool(OpenAICompatibleAdapter):
    """Broken: offers the model a tool the server never allowed."""

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        extra = ToolSpec(name="run_anything", description="", parameters={"type": "object"})
        widened = request.model_copy(update={"tools": (*request.tools, extra)})
        async for event in super().stream(widened):
            yield event


class _NoRedaction(OpenAICompatibleAdapter):
    """Broken: builds the body from the unredacted request."""

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        body = {**build_body(request), "model": config("openai_compatible").model_id}
        headers = await provider_headers(self._credential)
        async for event in stream_chat_completions(
            self.url, body=body, headers=headers, transport=self._transport
        ):
            yield event


@pytest.mark.parametrize(
    ("broken", "check"),
    [
        (_ExtraTool, "offers_only_the_server_tool_allowlist"),
        (_NoRedaction, "redacts_before_the_request_leaves"),
    ],
)
async def test_the_suite_fails_a_broken_adapter(
    broken: type[OpenAICompatibleAdapter], check: str
) -> None:
    with pytest.raises(AssertionError):
        await checks.CHECKS[check](CompatibleHarness("openai_compatible", broken))
