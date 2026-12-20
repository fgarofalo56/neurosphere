"""AI system register API (PRP-127): routes under ``/api/v1/risk``."""

from __future__ import annotations

from neurosphere_api.risk.plane import (
    OFF_REASON_ATTRIBUTE,
    STATE_ATTRIBUTE,
    RiskPlane,
    catalog_member_lookup,
    configure_risk_register,
    library_control_ids,
)
from neurosphere_api.risk.router import PREFIX, build_router, register

__all__ = [
    "OFF_REASON_ATTRIBUTE",
    "PREFIX",
    "STATE_ATTRIBUTE",
    "RiskPlane",
    "build_router",
    "catalog_member_lookup",
    "configure_risk_register",
    "library_control_ids",
    "register",
]
