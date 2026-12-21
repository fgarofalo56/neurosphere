"""No embedding input text, vector or token appears in logs or error messages."""

from __future__ import annotations

import logging
from typing import Any

import httpx
import pytest
from neurosphere_core.search.embedding import (
    CatalogText,
    EmbeddingBudget,
    EmbeddingError,
    EmbeddingService,
    EndpointEmbeddingProvider,
    TaskText,
)

SENSITIVE = "confidential-merger-codename"


class _Cred:
    async def get_token(self, *scopes: str) -> Any:
        return type("T", (), {"token": "tok-abcdef"})()


def _provider(handler: Any) -> EndpointEmbeddingProvider:
    return EndpointEmbeddingProvider(
        endpoint="https://res1.openai.azure.com",
        deployment="d",
        cloud="commercial",
        credential=_Cred(),
        model_id="m",
        dimensions=2,
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.parametrize("status", [400, 401, 403, 429, 500])
async def test_error_messages_carry_no_text_or_body(
    status: int, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text=f"echo {SENSITIVE} tok-abcdef")

    caplog.set_level(logging.DEBUG)
    with pytest.raises(EmbeddingError) as info:
        await _provider(handler).embed([TaskText(SENSITIVE)], "task")
    assert SENSITIVE not in str(info.value)
    assert "tok-abcdef" not in str(info.value)
    assert SENSITIVE not in caplog.text
    assert "tok-abcdef" not in caplog.text


async def test_service_run_logs_nothing_with_text(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.5, 0.5]}]})

    caplog.set_level(logging.DEBUG)
    service = EmbeddingService(_provider(handler), EmbeddingBudget())
    out = await service.embed_items({"a": CatalogText(SENSITIVE)}, service.budget.start_refresh())
    assert out.embedded == 1
    assert SENSITIVE not in caplog.text
    assert "0.5" not in caplog.text
