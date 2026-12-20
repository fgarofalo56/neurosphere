"""The installed incident service: ``app.state.incidents`` (set by the incidents builder)."""

from __future__ import annotations

from typing import Final

from fastapi import FastAPI
from neurosphere_core.incidents.service import IncidentService

__all__ = ["OFF_REASON_ATTRIBUTE", "STATE_ATTRIBUTE", "configure_incidents"]

STATE_ATTRIBUTE: Final = "incidents"
OFF_REASON_ATTRIBUTE: Final = "incidents_off_reason"


def configure_incidents(
    app: FastAPI, service: IncidentService | None, off_reason: str | None
) -> None:
    setattr(app.state, STATE_ATTRIBUTE, service)
    setattr(app.state, OFF_REASON_ATTRIBUTE, off_reason)
