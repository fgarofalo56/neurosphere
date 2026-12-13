"""PRP-88 item 6c: ``load_write_target_entries`` and a platform with no backend.

Off Azure the stored-settings port is missing: ``PortUnavailableError`` must reach the caller (the
API and worker refuse) instead of being swallowed by the "store unavailable, env applies"
fallback. On Azure an ordinary read failure still falls back to the environment (an empty tuple).
"""

from __future__ import annotations

from typing import Any

import neurosphere_core.platform.registry as registry_module
import pytest
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.cloud import Settings
from neurosphere_core.errors import CapabilityUnavailableError
from neurosphere_core.platform import DeploymentTarget
from neurosphere_workers.runtime import factories
from neurosphere_workers.runtime.settings import AuthSettings, StoreSettings, WorkerSettings


def _config(platform: DeploymentTarget) -> factories.RuntimeConfig:
    return factories.RuntimeConfig(
        Settings(env="local", platform=platform),
        WorkerSettings(),
        StoreSettings(),
        AuthSettings(customer_id="synthco"),  # type: ignore[arg-type]
    )


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NS_PLATFORM", raising=False)
    # These tests are about a platform with NO adapter; the installed ones register ports (PRP-89).
    monkeypatch.setattr(registry_module, "entry_points", lambda *, group: [])


@pytest.mark.parametrize(
    "target", (DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES)
)
async def test_a_missing_backend_is_not_swallowed_off_azure(target: DeploymentTarget) -> None:
    async with ClientLifetime() as lifetime:
        with pytest.raises(CapabilityUnavailableError) as info:
            await factories.load_write_target_entries(_config(target), lifetime)
    assert info.value.reason == "platform_backend_missing"


async def test_an_ordinary_failure_still_falls_back_on_azure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def failing(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("store down")

    monkeypatch.setattr(factories, "load_stored_settings", failing)
    async with ClientLifetime() as lifetime:
        entries = await factories.load_write_target_entries(
            _config(DeploymentTarget.AZURE), lifetime
        )
    assert entries == ()
