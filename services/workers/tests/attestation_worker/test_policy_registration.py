"""The ``required_attestation`` evaluator is discovered by the PRP-105 registry (item 3)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from neurosphere_core.catalog.attestation.rule import RequiredAttestationEvaluator
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.governance.policy.rules import RuleBuildContext, build_rule_registry

from .attestation_worker_support import WORKER


class _Database:
    def get_container_client(self, name: str) -> object:
        return object()


class _Client:
    """The one call the plugin makes on the Cosmos client."""

    def __init__(self) -> None:
        self.names: list[str] = []

    def get_database_client(self, name: str) -> _Database:
        self.names.append(name)
        return _Database()


class _Scopes:
    async def get(self) -> Any:
        return WORKER


def _ctx(client: object | None) -> RuleBuildContext:
    repo = InMemoryCatalogRepository()
    return RuleBuildContext(
        catalog=repo,
        metrics=None,  # type: ignore[arg-type]
        access=None,  # type: ignore[arg-type]
        cosmos_client=client,
        cloud="commercial",
        scope_provider=_Scopes(),
        clock=lambda: datetime(2026, 12, 18, tzinfo=UTC),
    )


def test_with_a_cosmos_client_the_kind_is_available_and_builds_the_evaluator() -> None:
    client = _Client()
    registry = build_rule_registry(_ctx(client))
    assert registry.status("required_attestation") != "evaluator_unavailable"
    assert isinstance(registry.get("required_attestation"), RequiredAttestationEvaluator)
    assert client.names  # the attestation containers live in the shared database


def test_without_the_evaluator_prp_105_reports_it_unavailable_as_designed() -> None:
    registry = build_rule_registry(_ctx(None))
    assert registry.status("required_attestation") == "evaluator_unavailable"
    assert registry.get("required_attestation") is None
    assert registry.unavailable_reason("required_attestation") == "unavailable_in_deployment"
