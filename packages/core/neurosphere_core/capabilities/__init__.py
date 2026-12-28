"""Capability matrix: documentation-derived, source-cited service availability (PRP-02)."""

from neurosphere_core.capabilities.loader import (
    DATA_DIR,
    CapabilityMatrix,
    MatrixLoadError,
    Platform,
    derive_row_id,
    load_matrix,
    matrix_from_rows,
    row_key,
    row_platform,
)
from neurosphere_core.capabilities.validate import (
    AZURE_ONLY_SERVICES,
    PLATFORM_NOT_SUPPORTED,
    STALE_AFTER_DAYS,
    Analytics,
    CapabilityResult,
    DeploymentProfile,
    FeatureRequest,
    Hosting,
    ProfileResult,
    default_matrix,
    validate_profile,
)

__all__ = [
    "AZURE_ONLY_SERVICES",
    "DATA_DIR",
    "PLATFORM_NOT_SUPPORTED",
    "STALE_AFTER_DAYS",
    "Analytics",
    "CapabilityMatrix",
    "CapabilityResult",
    "DeploymentProfile",
    "FeatureRequest",
    "Hosting",
    "MatrixLoadError",
    "Platform",
    "ProfileResult",
    "default_matrix",
    "derive_row_id",
    "load_matrix",
    "matrix_from_rows",
    "row_key",
    "row_platform",
    "validate_profile",
]
