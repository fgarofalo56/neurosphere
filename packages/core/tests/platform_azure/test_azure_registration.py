"""PRP-87 item 3: ``register`` fills the Azure core ports, wrapping today's classes."""

from __future__ import annotations

import subprocess
import sys
from types import MappingProxyType
from typing import Any

import pytest
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.platform import DeploymentTarget, platform_profile_for
from neurosphere_core.platform.azure import AzureBackendContext, AzureTokenProvider, register
from neurosphere_core.platform.registry import BackendContext, BackendRegistry, PortName

EXPECTED = {
    PortName.catalog_repository,
    PortName.review_queue,
    PortName.aggregate_store,
    PortName.ledger_store,
    PortName.evaluation_store,
    PortName.recommendation_store,
    PortName.policy_store,
    PortName.policy_admin_store,
    PortName.revocation_store,
    PortName.audit_store,
    PortName.intent_store,
    PortName.execution_control,
    PortName.hitl_store,
    PortName.decision_store,
    PortName.price_snapshot_store,
    PortName.admin_config_store,
    PortName.mcp_server_store,
    PortName.gateway_store,
    PortName.siem_sink,
    PortName.search,
    PortName.index_sink,
    PortName.token_provider,
}


class FakeContainer:
    def __init__(self, name: str) -> None:
        self.name = name


class FakeDatabase:
    def __init__(self, name: str) -> None:
        self.name = name

    def get_container_client(self, name: str) -> FakeContainer:
        return FakeContainer(name)


class FakeClient:
    def __init__(self) -> None:
        self.databases: list[str] = []

    def get_database_client(self, name: str) -> FakeDatabase:
        self.databases.append(name)
        return FakeDatabase(name)


def _context(client: FakeClient, **options: Any) -> AzureBackendContext:
    settings = Settings(env="local", cloud=CloudName.COMMERCIAL)
    return AzureBackendContext(
        settings=settings,
        platform_profile=platform_profile_for(DeploymentTarget.AZURE, CloudName.COMMERCIAL),
        environ={},
        options=MappingProxyType(options),
        cosmos_client=lambda: client,
        database_name=lambda: "dbname",
    )


def _view() -> Any:
    registry = BackendRegistry()
    register(registry)
    return registry.for_target(DeploymentTarget.AZURE)


def test_register_fills_exactly_the_expected_core_ports() -> None:
    view = _view()
    assert {port for port in PortName if view.supports(port)} == EXPECTED


def test_event_and_object_store_ports_are_left_to_prp_88() -> None:
    view = _view()
    for port in (PortName.event_publisher, PortName.event_consumer, PortName.object_store):
        assert not view.supports(port)


def test_registering_twice_is_refused() -> None:
    registry = BackendRegistry()
    register(registry)
    with pytest.raises(ValueError, match="already registered"):
        register(registry)


def test_container_stores_use_todays_container_names() -> None:
    client = FakeClient()
    view = _view()
    ctx = _context(client)
    aggregates = view.create(PortName.aggregate_store, ctx)
    catalog = view.create(PortName.catalog_repository, ctx)
    assert type(aggregates).__name__ == "CosmosAggregateStore"
    assert type(catalog).__name__ == "CosmosCatalogRepository"
    assert getattr(aggregates, "_container").name == "aggregates"  # noqa: B009
    assert client.databases == ["dbname", "dbname"]


def test_option_overrides_the_container() -> None:
    ledger = _view().create(PortName.ledger_store, _context(FakeClient(), container="my_ledger"))
    assert type(ledger).__name__ == "CosmosLedgerStore"
    assert getattr(ledger, "_container").name == "my_ledger"  # noqa: B009


def test_audit_store_defaults_to_the_chain_and_tail_containers() -> None:
    store = _view().create(PortName.audit_store, _context(FakeClient()))
    assert type(store).__name__ == "CosmosAuditStore"
    assert getattr(store, "_container").name == "audit"  # noqa: B009
    assert getattr(store, "_tail_container").name == "audit_tail"  # noqa: B009


def test_from_client_stores_pass_the_builders_options() -> None:
    client = FakeClient()
    store = _view().create(
        PortName.revocation_store, _context(client, container="rev", retention_seconds=7)
    )
    assert type(store).__name__ == "CosmosRevocationStore"
    assert client.databases == ["dbname"]


def test_policy_store_passes_container_to_the_constructor() -> None:
    store = _view().create(PortName.policy_store, _context(FakeClient(), container="pol"))
    assert type(store).__name__ == "CosmosPolicyRepository"
    assert getattr(store, "_container").name == "pol"  # noqa: B009


def test_token_provider_wraps_the_callers_credential() -> None:
    sentinel: Any = object()
    provider = _view().create(PortName.token_provider, _context(FakeClient(), credential=sentinel))
    assert isinstance(provider, AzureTokenProvider)
    assert getattr(provider, "_credential") is sentinel  # noqa: B009


def test_a_plain_backend_context_is_refused() -> None:
    plain = BackendContext(
        settings=Settings(env="local", cloud=CloudName.COMMERCIAL),
        platform_profile=platform_profile_for(DeploymentTarget.AZURE, CloudName.COMMERCIAL),
        environ={},
    )
    with pytest.raises(TypeError, match="AzureBackendContext"):
        _view().create(PortName.aggregate_store, plain)


def test_neutral_platform_modules_do_not_import_the_azure_provider() -> None:
    code = (
        "import sys, neurosphere_core.platform, neurosphere_core.platform.ports;"
        "sys.exit(1 if 'neurosphere_core.platform.azure' in sys.modules else 0)"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, check=False)  # noqa: S603
    assert result.returncode == 0, result.stderr.decode()
