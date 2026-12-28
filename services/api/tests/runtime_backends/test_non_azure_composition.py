"""PRP-87 criterion 2: a non-Azure target with no adapter composes, ``/readyz`` is 503, and no
Azure client or credential is ever constructed."""

from __future__ import annotations

import sys
from typing import Any

import neurosphere_core.platform.registry as registry_module
import pytest
from fastapi.testclient import TestClient
from neurosphere_api.app import create_app
from neurosphere_api.runtime import compose_app
from neurosphere_api.runtime.status import STARTUP_STEPS
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.platform import DeploymentTarget
from runtime_api.runtime_helpers import configure_auth_env  # pyright: ignore[reportMissingImports]

#: Components that build their own store through ``ctx.port``: no backend, so this exact reason.
_STORE_BACKED = (
    "policy_store",
    "revocation",
    "catalog",
    "aggregates",
    "ledger",
    "evaluation",
    "recommendations",
    "replay",
    "audit",
)
#: Components that need another component (they do not touch a store); they fail with the
#: reason of the missing dependency, which is itself one of the store-backed ones above.
_DEPENDENT = {
    "authz": "policy_store_unavailable",
    "federation": "authenticator_unavailable",
    "review_router": "audit_repository_unavailable",
    "hitl": "audit_repository_unavailable",
    "map": "catalog_graph_unavailable",
    "action_plane": "audit_repository_unavailable",
    "reports": "catalog_repository_unavailable",
    "mcp_admin": "audit_repository_unavailable",
    "realtime": "aggregate_reader_unavailable",
    "gateway_plane": "audit_repository_unavailable",
}
#: Optional components: disabled by default or because a dependency above is missing (the
#: reason is logged, never reported), so they never reach their own store.
_OPTIONAL_DISABLED = (
    "copilot",
    "mcp_server",
    "ingest",
    "scan",
    "analytics_adapter",
    "policy_admin",
    "revocation_service",
    "admin_connectors",
    "admin_producers",
    "admin_platform",
    "audit_siem",
    "admin_system",
    "agent_matcher",
    "sources_status",
    "catalog_revisions",
    "admin_coverage",
    "agent_identity",
    "interaction_capture",
    "interaction_explorer",
    "governance_policy",
    "tool_guard",
    "governance_decide",
    "notifications",
    "quarantine_reader",
    "risk_register",
    "incidents",
    "attestation",
    "governance_checks",  # PRP-129: disabled without a catalog repository
    "safety_evaluations",  # PRP-131: disabled without a catalog repository
    "cards",
    "product_metrics",  # PRP-134: disabled without a Cosmos database outside local
    "embedding",  # PRP-135: disabled unless NS_EMBEDDING_PROVIDER is set
)


def _forbid(monkeypatch: pytest.MonkeyPatch, original: Any, label: str) -> list[str]:
    """Replace every module-level reference to ``original`` with a raising stand-in."""
    calls: list[str] = []

    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        calls.append(label)
        raise AssertionError(f"{label} must not be called off Azure")

    for module in list(sys.modules.values()):
        namespace = getattr(module, "__dict__", None)
        if not isinstance(namespace, dict):
            continue
        for name, value in list(namespace.items()):
            if value is original:
                monkeypatch.setattr(module, name, forbidden)
    return calls


def test_kubernetes_without_an_adapter_composes_and_is_not_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from azure.identity import DefaultAzureCredential as SyncCredential
    from azure.identity.aio import DefaultAzureCredential as AioCredential
    from neurosphere_core.clients import create_cosmos_client

    monkeypatch.setattr(registry_module, "entry_points", lambda *, group: [])
    monkeypatch.setenv("NS_PLATFORM", "kubernetes")
    configure_auth_env(monkeypatch)
    forbidden = [
        *_forbid(monkeypatch, create_cosmos_client, "create_cosmos_client"),
        *_forbid(monkeypatch, AioCredential, "DefaultAzureCredential"),
        *_forbid(monkeypatch, SyncCredential, "DefaultAzureCredential(sync)"),
    ]
    settings = Settings()
    assert settings.platform is DeploymentTarget.KUBERNETES
    assert settings.cloud in (None, CloudName.COMMERCIAL)
    app = create_app(settings)
    registry = compose_app(app, settings, env_probes=())
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/readyz")
    body = response.json()
    assert response.status_code == 503
    assert set(body) == {"status", "dependencies"}
    assert body["status"] == "not_ready"
    # Store-backed components are unavailable and report reason codes only.
    for name in _STORE_BACKED:
        status = registry.get(name)
        assert (status.state, status.reason) == ("failed", "platform_backend_missing"), name
    assert all(isinstance(value, str) for value in body["dependencies"].values())
    assert forbidden == []
    # Every other component is accounted for: it builds nothing durable itself.
    for name, reason in _DEPENDENT.items():
        status = registry.get(name)
        assert (status.state, status.reason) == ("failed", reason), name
    for name in _OPTIONAL_DISABLED:
        assert registry.get(name).state == "disabled", name
    classified = {*_STORE_BACKED, *_DEPENDENT, *_OPTIONAL_DISABLED, *STARTUP_STEPS}
    assert {status.name for status in registry.snapshot()} == classified
    # Nothing reports ``ok`` off Azure except the startup steps (nothing to run).
    assert [s.name for s in registry.snapshot() if s.state == "ok"] == list(STARTUP_STEPS)


def test_azure_default_still_composes_the_cosmos_unconfigured_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_auth_env(monkeypatch)
    settings = Settings()
    app = create_app(settings)
    registry = compose_app(app, settings, env_probes=())
    assert registry.get("policy_store").reason == "cosmos_unconfigured"
