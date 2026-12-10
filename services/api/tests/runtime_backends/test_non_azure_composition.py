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
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.platform import DeploymentTarget
from runtime_api.runtime_helpers import configure_auth_env  # pyright: ignore[reportMissingImports]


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
    for name in ("policy_store", "revocation", "catalog", "aggregates", "ledger"):
        status = registry.get(name)
        assert status.state == "failed"
        assert status.reason is not None
    assert registry.get("policy_store").reason == "platform_backend_missing"
    assert all(isinstance(value, str) for value in body["dependencies"].values())
    assert forbidden == []
    # TODO(PRP-87 item 5b): once every builder goes through ``ctx.port``, assert that EVERY
    # store-backed component reports ``failed("platform_backend_missing")``; until then a builder
    # not yet rewired may report another reason.


def test_azure_default_still_composes_the_cosmos_unconfigured_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_auth_env(monkeypatch)
    settings = Settings()
    app = create_app(settings)
    registry = compose_app(app, settings, env_probes=())
    assert registry.get("policy_store").reason == "cosmos_unconfigured"
