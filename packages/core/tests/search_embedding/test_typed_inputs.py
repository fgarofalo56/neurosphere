"""Content guard: only the three typed inputs reach a provider."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_contracts.query.v1.budget import Budget
from neurosphere_core.search import SearchRequest
from neurosphere_core.search.embedding import (
    CatalogText,
    DocsPassageText,
    EmbeddingBudget,
    EmbeddingInputRefused,
    EmbeddingService,
    FixtureEmbeddingProvider,
    TaskText,
    purpose_of,
)


class _InteractionRecord:
    """Stands in for a captured interaction, an audit payload or a telemetry body."""

    text = "captured prompt and response"


@pytest.mark.parametrize(
    "bad",
    [
        "a plain string",
        {"text": "a dict"},
        _InteractionRecord(),
        SearchRequest(term="x", budget=Budget(timeout_ms=10, limit=1, max_depth=0)),
        CatalogText(""),
        TaskText("   "),
        None,
    ],
)
async def test_other_types_are_refused(bad: Any) -> None:
    provider = FixtureEmbeddingProvider()
    with pytest.raises(EmbeddingInputRefused):
        await provider.embed([bad], "task")
    assert provider.calls == 0


async def test_service_refuses_untyped_items_before_any_call() -> None:
    provider = FixtureEmbeddingProvider()
    service = EmbeddingService(provider, EmbeddingBudget())
    with pytest.raises(EmbeddingInputRefused):
        await service.embed_items({"x": _InteractionRecord()}, service.budget.start_refresh())  # type: ignore[dict-item]
    assert provider.calls == 0
    assert service.budget.counter().used_today == 0


async def test_purpose_must_match_the_type() -> None:
    provider = FixtureEmbeddingProvider()
    with pytest.raises(EmbeddingInputRefused):
        await provider.embed([CatalogText("agent text")], "docs")
    assert purpose_of(DocsPassageText("passage")) == "docs"


def test_repr_never_shows_the_text() -> None:
    assert "secret words" not in repr(CatalogText("secret words"))
