"""Hosting-target axis (NS_PLATFORM). Import-light: no vendor SDKs."""

from neurosphere_core.platform.target import (
    DeploymentTarget,
    PlatformConfigError,
    PlatformProfile,
    platform_profile_for,
)

__all__ = ["DeploymentTarget", "PlatformConfigError", "PlatformProfile", "platform_profile_for"]
