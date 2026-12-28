"""PRP-94: the worker's pseudonym key off Azure, on Entra and OIDC deployments alike."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from neurosphere_core.errors import DependencyTransientError
from neurosphere_workers.runtime import identity
from neurosphere_workers.runtime.roles import RoleConfigError
from neurosphere_workers.runtime.settings import AuthSettings
from pydantic import SecretStr

CANARY = "zcanaryz" + uuid.uuid4().hex
REFERENCE = "vault:secret#neurosphere/auth#pseudonym"


@pytest.fixture(autouse=True)
def _production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_ENV", "prod")
    monkeypatch.setenv("NS_CLOUD", "commercial")
    monkeypatch.setenv("NS_PLATFORM", "kubernetes")
    monkeypatch.delenv("NS_AUTH_PSEUDONYM_KEY", raising=False)
    monkeypatch.setenv("NS_AUTH_PSEUDONYM_KEY_REFERENCE", REFERENCE)


@pytest.mark.parametrize("provider", ["entra", "oidc"])
def test_the_key_comes_from_the_named_secret(
    provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def read(text: str, _settings: Any) -> SecretStr:
        asked.append(text)
        return SecretStr(CANARY)

    monkeypatch.setenv("NS_AUTH_PROVIDER", provider)
    monkeypatch.setattr(identity, "read_named_secret", read)
    key = identity.resolve_pseudonym_key(AuthSettings(), env="prod")
    assert asked == [REFERENCE] and key.reference == REFERENCE
    assert CANARY not in repr(key)


def test_an_unreadable_secret_idles_the_role(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_text: str, _settings: Any) -> SecretStr:
        raise DependencyTransientError(CANARY, reason="credential_unavailable")

    monkeypatch.setattr(identity, "read_named_secret", fail)
    with pytest.raises(RoleConfigError) as caught:
        identity.resolve_pseudonym_key(AuthSettings(), env="prod")
    assert caught.value.reason == "pseudonym_key_unavailable"
    assert caught.value.__context__ is None and CANARY not in repr(caught.value)
