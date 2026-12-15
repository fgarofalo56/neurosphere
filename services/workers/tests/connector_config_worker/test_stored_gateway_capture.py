"""PRP-111 D12: a stored gateway_poll config takes the capture switch from the worker environment.

The switch is an operator decision on the worker (GD-27), never an admin setting: a saved
``capture_enabled`` is refused, and no other variable reaches the stored settings.
"""

from __future__ import annotations

import pytest
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_workers.connector_config import stored
from neurosphere_workers.ingestion.gateway_poll.settings import (
    CAPTURE_ENABLED_ENV,
    GatewayPollSettings,
)

from .support import ENV_NAMES, gateway


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (*ENV_NAMES, CAPTURE_ENABLED_ENV):
        monkeypatch.delenv(name, raising=False)


def _build(**settings: object) -> stored.StoredGatewayPollSettings:
    return stored.build_gateway_poll(ConnectorConfig.model_validate(gateway(**settings)))


def test_the_env_name_is_the_field_alias() -> None:
    assert CAPTURE_ENABLED_ENV == "NS_GATEWAY_POLL_CAPTURE_ENABLED"
    assert GatewayPollSettings.model_fields["capture_enabled"].validation_alias == (
        CAPTURE_ENABLED_ENV
    )


@pytest.mark.parametrize(("raw", "expected"), [("true", True), ("1", True), ("false", False)])
def test_env_switch_reaches_a_stored_config(
    raw: str, expected: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(CAPTURE_ENABLED_ENV, raw)
    assert _build().capture_enabled is expected


def test_env_unset_means_off() -> None:
    assert _build().capture_enabled is False


def test_an_unreadable_env_value_is_refused_not_guessed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CAPTURE_ENABLED_ENV, "maybe")
    with pytest.raises(InvalidSchemaError) as refused:
        _build()
    assert refused.value.reason == "connector_setting_invalid"


# The upper-case env name itself is already refused by the contract's key pattern.
@pytest.mark.parametrize("key", ["capture_enabled", CAPTURE_ENABLED_ENV.lower()])
def test_a_saved_capture_switch_is_refused(key: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CAPTURE_ENABLED_ENV, "true")
    assert "capture_enabled" not in stored.ALLOWED_SETTINGS["gateway_poll"]
    with pytest.raises(InvalidSchemaError) as refused:
        _build(**{key: True})
    assert refused.value.reason == "connector_setting_unknown"
    assert [issue.pointer for issue in refused.value.errors or ()] == [f"/settings/{key}"]


def test_no_other_env_variable_leaks_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CAPTURE_ENABLED_ENV, "true")
    leaks = {
        "NS_GATEWAY_POLL_INTERVAL_SECONDS": "5",
        "NS_GATEWAY_POLL_BATCH_SIZE": "7",
        "NS_GATEWAY_POLL_DOMAIN_IDS": "dom-leak",
        "NS_GATEWAY_POLL_PRODUCER_SECRET": "env-secret",
        "NS_GATEWAY_POLL_ALLOW_UNVERIFIED_GOVERNMENT": "true",
        "NS_GATEWAY_POLL_CAPTURE_POSTS_PER_SECOND": "19",
        "NS_GATEWAY_POLL_CAPTURE_TICK_DEADLINE_SECONDS": "5",
        "NS_API_BASE_URL": "http://env-leak.invalid",
    }
    for name, value in leaks.items():
        monkeypatch.setenv(name, value)
    built = _build()
    defaults = stored.StoredGatewayPollSettings(
        domain_ids=built.domain_ids, api_base_url="http://api.invalid"
    )
    assert built.capture_enabled is True
    assert built.model_dump(exclude={"capture_enabled"}) == defaults.model_dump(
        exclude={"capture_enabled"}
    )
    assert built.api_base_url == "http://api.invalid"
    assert built.producer_secret is None
