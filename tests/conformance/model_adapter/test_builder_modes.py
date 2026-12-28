"""PRP-95 item 7: the copilot builder accepts the new modes; no live endpoint is contacted."""

from __future__ import annotations

import pytest
from neurosphere_api.runtime.builders.copilot import CopilotRuntimeSettings
from neurosphere_core.copilot.models.protocol import PORTABLE_ADAPTER_KINDS


@pytest.mark.parametrize("mode", PORTABLE_ADAPTER_KINDS)
def test_the_mode_maps_the_deployment_setting_to_a_model_id(
    mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = {
        "MODE": mode,
        "ENDPOINT": "https://models.example.internal/v1",
        "DEPLOYMENT": "vendor/model-1:0",
        "REGION": "us-east-1",
        "MODEL_FEATURE": "model_example",
        "APPROVED_HOSTS": "models.example.internal",
    }
    for name, value in values.items():
        monkeypatch.setenv(f"NS_COPILOT_{name}", value)
    settings = CopilotRuntimeSettings()
    config = settings.adapter_config()
    assert (config.kind, config.model_id, config.deployment) == (mode, "vendor/model-1:0", None)
    assert settings.approved_hosts == "models.example.internal"
