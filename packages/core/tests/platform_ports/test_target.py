"""PRP-85 item 2: NS_PLATFORM hosting axis and PlatformProfile."""

from __future__ import annotations

import pytest
from neurosphere_core.cloud import CloudName, Settings, load_settings, profile_for
from neurosphere_core.platform import (
    DeploymentTarget,
    PlatformConfigError,
    PlatformProfile,
    platform_profile_for,
)
from pydantic import ValidationError


def _env(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    for key in ("NS_ENV", "NS_CLOUD", "NS_PLATFORM"):
        monkeypatch.delenv(key, raising=False)
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def test_unset_defaults_to_azure(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch)
    s = load_settings()
    assert s.platform is DeploymentTarget.AZURE
    assert s.platform_profile.cloud_profile == s.cloud_profile
    assert s.platform_profile.azure_features_available is True


@pytest.mark.parametrize("platform", ["aws", "gcp", "kubernetes"])
def test_non_azure_with_government_fails(monkeypatch: pytest.MonkeyPatch, platform: str) -> None:
    _env(monkeypatch, NS_ENV="prod", NS_CLOUD="government", NS_PLATFORM=platform)
    with pytest.raises(ValidationError, match="NS_PLATFORM"):
        load_settings()


@pytest.mark.parametrize("value", ["oracle", "AZURE ", ""])
def test_unknown_platform_fails(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    _env(monkeypatch, NS_PLATFORM=value)
    with pytest.raises(ValidationError):
        load_settings()


def test_kubernetes_commercial_has_no_azure_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, NS_ENV="prod", NS_CLOUD="commercial", NS_PLATFORM="kubernetes")
    p = load_settings().platform_profile
    assert p.target is DeploymentTarget.KUBERNETES
    assert p.boundary is CloudName.COMMERCIAL
    assert p.cloud_profile is None
    assert p.azure_features_available is False


def test_azure_government_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, NS_ENV="prod", NS_CLOUD="government", NS_PLATFORM="azure")
    s = load_settings()
    assert s.platform_profile.cloud_profile == profile_for(CloudName.GOVERNMENT)
    assert s.platform_profile.boundary is CloudName.GOVERNMENT


def test_platform_profile_for_rejects_government_non_azure() -> None:
    with pytest.raises(PlatformConfigError, match="NS_PLATFORM"):
        platform_profile_for(DeploymentTarget.AWS, CloudName.GOVERNMENT)


def test_platform_profile_frozen() -> None:
    p = platform_profile_for(DeploymentTarget.GCP, CloudName.COMMERCIAL)
    with pytest.raises(ValidationError):
        p.target = DeploymentTarget.AZURE  # type: ignore[misc]
    assert isinstance(p, PlatformProfile)


def test_settings_still_frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch)
    with pytest.raises(ValidationError):
        Settings().platform = DeploymentTarget.AWS  # type: ignore[misc]
