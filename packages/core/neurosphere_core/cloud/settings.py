"""Startup settings: NS_CLOUD, NS_PLATFORM, NS_ENV read once, frozen. Unknown values fail."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, Self

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_core.cloud.profile import CloudName, CloudProfile, profile_for
from neurosphere_core.platform._names import DeploymentTarget

if TYPE_CHECKING:
    from neurosphere_core.platform.target import PlatformProfile


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NS_", frozen=True, extra="forbid")

    env: Literal["local", "dev", "test", "staging", "prod"] = "local"
    cloud: CloudName | None = None
    platform: DeploymentTarget = DeploymentTarget.AZURE

    @model_validator(mode="after")
    def _cloud_required_outside_local(self) -> Self:
        if self.cloud is None and self.env != "local":
            raise ValueError(
                "NS_CLOUD (commercial|government) is required when NS_ENV is not local"
            )
        return self

    @model_validator(mode="after")
    def _platform_supported_in_boundary(self) -> Self:
        # Raises PlatformConfigError (a ValueError) naming NS_PLATFORM for e.g. government + aws.
        self.platform_profile  # noqa: B018 - evaluated for its validation side effect
        return self

    @property
    def platform_profile(self) -> PlatformProfile:
        # Lazy import: platform.target imports cloud.profile, so a top-level import would cycle.
        from neurosphere_core.platform.target import platform_profile_for

        return platform_profile_for(self.platform, self.cloud or CloudName.COMMERCIAL)

    @property
    def cloud_profile(self) -> CloudProfile:
        # Only NS_ENV=local may fall back to Commercial; every other env is validated above.
        return profile_for(self.cloud or CloudName.COMMERCIAL)


def load_settings() -> Settings:
    """Read the environment once. Callers keep the returned frozen object; no module cache."""
    return Settings()
