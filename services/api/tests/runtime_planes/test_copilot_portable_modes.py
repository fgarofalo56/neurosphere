"""PRP-95 item 7: the portable copilot modes in the composed builder. No model is called."""

from __future__ import annotations

import pytest
from neurosphere_api.runtime.builders import copilot as copilot_builder
from neurosphere_core.cloud import Settings
from runtime_api.runtime_helpers import compose  # pyright: ignore[reportMissingImports]

from .planes_helpers import ch, compose_planes, configure_auth_env

URL = "https://models.example.internal/v1"


@pytest.fixture(autouse=True)
def _auth(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_auth_env(monkeypatch)


def _env(monkeypatch: pytest.MonkeyPatch, mode: str, **extra: str) -> None:
    values = {
        "MODE": mode,
        "ENDPOINT": URL,
        "DEPLOYMENT": "vendor/model-1:0",
        "REGION": "us-east-1",
        "MODEL_FEATURE": "model_example",
        **extra,
    }
    for name, value in values.items():
        monkeypatch.setenv(f"NS_COPILOT_{name}", value)


def test_bedrock_mode_boots_with_a_prebuilt_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, "bedrock")
    planes = compose_planes(model_adapter=ch.ScriptedAdapter(ch.say("Nothing changed.")))
    assert planes.registry.get("copilot").state == "ok"


@pytest.mark.parametrize(
    ("platform", "hosts", "code"),
    [
        ("kubernetes", "", "endpoint_not_approved"),
        ("kubernetes", "example.internal", "endpoint_not_approved"),
        ("kubernetes", "models.example.internal", "not_verified"),
        ("azure", "models.example.internal", "platform_not_supported"),
    ],
)
def test_a_portable_mode_is_refused_with_a_reason(
    monkeypatch: pytest.MonkeyPatch, platform: str, hosts: str, code: str
) -> None:
    monkeypatch.setenv("NS_PLATFORM", platform)
    _env(monkeypatch, "openai_compatible", APPROVED_HOSTS=hosts)
    composed = compose(builders=(copilot_builder.BUILDER,), settings=Settings())
    copilot = composed.registry.get("copilot")
    assert (copilot.state, copilot.code) == ("failed", code)
