"""PRP-76 item 2: the ``catalog_revisions`` builder (optional component, shared Cosmos client)."""

from __future__ import annotations

import pytest
from neurosphere_api.runtime import CompositionOverrides
from neurosphere_api.runtime.builders import catalog_revisions as builder
from neurosphere_api.runtime.builders import default_builders
from neurosphere_api.runtime.status import OPTIONAL_COMPONENTS
from neurosphere_core.catalog.revisions import (
    CosmosRevisionStore,
    InMemoryRevisionStore,
)
from neurosphere_core.cloud import CloudName, Settings
from runtime_api import runtime_helpers  # pyright: ignore[reportMissingImports]
from runtime_api.runtime_helpers import (  # pyright: ignore[reportMissingImports]
    FakeCosmosClient,
    compose,
)


@pytest.fixture(autouse=True)
def _auth(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime_helpers.configure_auth_env(monkeypatch)
    monkeypatch.setenv("NS_ENV", "local")


def test_component_is_optional_and_registered_once() -> None:
    assert "catalog_revisions" in OPTIONAL_COMPONENTS
    claimed = [n for spec in default_builders() for n in spec.components]
    assert claimed.count("catalog_revisions") == 1
    assert builder.BUILDER in default_builders()


def test_local_without_cosmos_uses_the_in_memory_store() -> None:
    composed = compose(builders=(builder.BUILDER,))
    assert composed.registry.get("catalog_revisions").state == "ok"
    assert isinstance(composed.app.state.catalog_revisions, InMemoryRevisionStore)


def test_cosmos_on_the_shared_client_wins_even_under_local() -> None:
    cosmos = FakeCosmosClient()
    overrides = CompositionOverrides(cosmos_client_factory=lambda: cosmos)
    composed = compose(overrides, builders=(builder.BUILDER,))
    assert composed.registry.get("catalog_revisions").state == "ok"
    assert isinstance(composed.app.state.catalog_revisions, CosmosRevisionStore)
    assert cosmos.created_databases == []  # no second client or database


def test_non_local_without_cosmos_is_disabled_not_in_memory() -> None:
    settings = Settings(env="dev", cloud=CloudName.COMMERCIAL)
    composed = compose(builders=(builder.BUILDER,), settings=settings)
    status = composed.registry.get("catalog_revisions")
    assert status.state == "disabled"
    assert not status.blocks_readiness
    assert composed.app.state.catalog_revisions is None


def test_override_backend_is_used_and_validated() -> None:
    store = InMemoryRevisionStore()
    composed = compose(
        CompositionOverrides(backends={"catalog_revisions": store}), builders=(builder.BUILDER,)
    )
    assert composed.app.state.catalog_revisions is store
    bad = compose(
        CompositionOverrides(backends={"catalog_revisions": object()}),
        builders=(builder.BUILDER,),
    )
    assert bad.app.state.catalog_revisions is None
    assert bad.registry.get("catalog_revisions").state == "disabled"
