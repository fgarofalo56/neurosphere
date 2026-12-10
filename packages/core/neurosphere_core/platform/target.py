"""Hosting axis: where NeuroSphere runs (NS_PLATFORM), independent of NS_CLOUD."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from neurosphere_core.cloud.profile import CloudName, CloudProfile, profile_for
from neurosphere_core.platform._names import DeploymentTarget, PlatformConfigError

__all__ = ["DeploymentTarget", "PlatformConfigError", "PlatformProfile", "platform_profile_for"]


class PlatformProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    target: DeploymentTarget
    boundary: CloudName
    cloud_profile: CloudProfile | None
    azure_features_available: bool


def platform_profile_for(target: DeploymentTarget, boundary: CloudName) -> PlatformProfile:
    """Return the frozen profile for ``target`` inside ``boundary``; unsupported pairs fail."""
    if boundary is CloudName.GOVERNMENT and target is not DeploymentTarget.AZURE:
        raise PlatformConfigError(
            f"NS_PLATFORM={target.value} is not supported with NS_CLOUD=government; "
            "only NS_PLATFORM=azure is available in the Government boundary"
        )
    azure = target is DeploymentTarget.AZURE
    return PlatformProfile(
        target=target,
        boundary=boundary,
        cloud_profile=profile_for(boundary) if azure else None,
        azure_features_available=azure,
    )
