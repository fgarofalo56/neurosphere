"""PRP-135 composition: default off is untouched; hybrid only with a healthy provider."""

from __future__ import annotations

from typing import Any

import pytest
from authz.authz_helpers import FakeClock  # pyright: ignore[reportMissingImports]
from neurosphere_api.runtime.builders.embedding import EmbeddingRuntime
from neurosphere_api.runtime.builders.search import SearchRuntime
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.search.azure import catalog_index_definition
from neurosphere_core.search.embedding import providers
from runtime_api.runtime_helpers import (  # pyright: ignore[reportMissingImports]
    Composed,
    compose,
    configure_auth_env,
)

from .data_helpers import builders_with_real_data, data_overrides
from .test_search_builder import BODY as _BODY
from .test_search_builder import SEARCH_URL, _ids, _seed


def _compose(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> Composed:
    configure_auth_env(monkeypatch)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    clock = FakeClock()
    overrides = data_overrides(clock)
    repo = overrides.backends["catalog_repository"]
    assert isinstance(repo, InMemoryCatalogRepository)
    from .test_search_builder import FINANCE, HR

    _seed(repo, "support-bot", FINANCE, "payroll triage helper")
    _seed(repo, "hr-bot", HR, "payroll secrets agent")
    return compose(overrides, builders=builders_with_real_data(), clock=clock)


def _runtime(composed: Composed) -> SearchRuntime:
    runtime = composed.app.state.search_runtime
    assert isinstance(runtime, SearchRuntime)
    return runtime


def test_default_off_constructs_no_provider_and_changes_no_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[str] = []
    real_init = providers.FixtureEmbeddingProvider.__init__

    def spy(self: Any) -> None:
        built.append("fixture")
        real_init(self)

    monkeypatch.setattr(providers.FixtureEmbeddingProvider, "__init__", spy)
    composed = _compose(monkeypatch, {"NS_SEARCH_PROVIDER": "fixture"})
    assert built == []
    assert composed.registry.get("embedding").state == "disabled"
    runtime = _runtime(composed)
    assert runtime.hybrid is False and runtime.hybrid_reason is None
    state_runtime = composed.app.state.embedding_runtime
    assert isinstance(state_runtime, EmbeddingRuntime)
    assert state_runtime.service is None and state_runtime.provider == "none"
    # the index definition an operator would create is the lexical one, byte for byte
    assert "vectorSearch" not in catalog_index_definition().as_dict()
    # and the response has the same shape as before (no ranking claim)
    with composed.client() as client:
        response = client.post(SEARCH_URL, json=_BODY, headers=composed.auth())
    assert response.status_code == 200
    assert "ranking" not in response.text


def test_hybrid_mode_without_a_provider_stays_lexical(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, {"NS_SEARCH_PROVIDER": "fixture", "NS_SEARCH_MODE": "hybrid"})
    runtime = _runtime(composed)
    assert runtime.hybrid is False
    assert runtime.hybrid_reason == "embedding_disabled"
    assert len(_ids(composed)) == 1


def test_hybrid_with_the_fixture_provider_is_composed_and_scoped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed = _compose(
        monkeypatch,
        {
            "NS_SEARCH_PROVIDER": "fixture",
            "NS_SEARCH_MODE": "hybrid",
            "NS_EMBEDDING_PROVIDER": "fixture",
        },
    )
    assert composed.registry.get("embedding").state == "ok"
    runtime = _runtime(composed)
    assert runtime.hybrid is True
    ids = _ids(composed)
    assert ids and all(":agent:hr-bot" not in i for i in ids)  # the restricted domain never shows
    assert ids[0].endswith(":agent:support-bot")


def test_endpoint_without_a_verified_row_is_disabled_with_a_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed = _compose(
        monkeypatch,
        {
            "NS_SEARCH_PROVIDER": "fixture",
            "NS_SEARCH_MODE": "hybrid",
            "NS_EMBEDDING_PROVIDER": "endpoint",
            "NS_EMBEDDING_ENDPOINT": "https://res1.openai.azure.com",
            "NS_EMBEDDING_DEPLOYMENT": "emb1",
            "NS_EMBEDDING_REGION": "westeurope",
        },
    )
    assert composed.registry.get("embedding").state == "disabled"
    assert composed.registry.get("embedding").blocks_readiness is False
    state_runtime = composed.app.state.embedding_runtime
    assert state_runtime.reason == "embedding_capability_unavailable"
    runtime = _runtime(composed)
    assert runtime.hybrid is False
    assert runtime.hybrid_reason == "embedding_capability_unavailable"
    assert len(_ids(composed)) == 1  # search stays lexical


def test_bad_embedding_settings_fail_only_the_embedding_component(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed = _compose(
        monkeypatch, {"NS_SEARCH_PROVIDER": "fixture", "NS_EMBEDDING_PROVIDER": "openai"}
    )
    assert composed.registry.get("embedding").reason == "embedding_settings_invalid"
    assert composed.registry.get("catalog").state == "ok"
