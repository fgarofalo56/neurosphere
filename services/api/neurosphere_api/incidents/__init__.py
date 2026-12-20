"""Incidents and alert rules API (PRP-132): incidents and admin alert-rule routes."""

from __future__ import annotations

from neurosphere_api.incidents.plane import (
    OFF_REASON_ATTRIBUTE,
    STATE_ATTRIBUTE,
    configure_incidents,
)
from neurosphere_api.incidents.router import PREFIX, RULES_PREFIX, build_router, register

__all__ = [
    "OFF_REASON_ATTRIBUTE",
    "PREFIX",
    "RULES_PREFIX",
    "STATE_ATTRIBUTE",
    "build_router",
    "configure_incidents",
    "register",
]
