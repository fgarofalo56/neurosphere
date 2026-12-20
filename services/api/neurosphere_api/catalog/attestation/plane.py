"""The installed attestation service: ``app.state.attestation`` (set by the attestation builder)."""

from __future__ import annotations

from typing import Final

from fastapi import FastAPI
from neurosphere_core.catalog.attestation.service import AttestationService

__all__ = ["OFF_REASON_ATTRIBUTE", "STATE_ATTRIBUTE", "configure_attestation"]

STATE_ATTRIBUTE: Final = "attestation"
OFF_REASON_ATTRIBUTE: Final = "attestation_off_reason"


def configure_attestation(
    app: FastAPI, service: AttestationService | None, off_reason: str | None
) -> None:
    setattr(app.state, STATE_ATTRIBUTE, service)
    setattr(app.state, OFF_REASON_ATTRIBUTE, off_reason)
