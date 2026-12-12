"""Leaf definitions (no neurosphere imports) so cloud.settings avoids an import cycle."""

from __future__ import annotations

from enum import StrEnum


class DeploymentTarget(StrEnum):
    AZURE = "azure"
    AWS = "aws"
    GCP = "gcp"
    KUBERNETES = "kubernetes"


class PlatformConfigError(ValueError):
    """Unsupported NS_PLATFORM / NS_CLOUD combination. ValueError so pydantic reports it."""
