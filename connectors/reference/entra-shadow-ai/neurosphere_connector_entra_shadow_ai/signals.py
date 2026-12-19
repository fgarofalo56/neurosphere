"""Which sources were verified and built (docs/connectors/verification/entra-shadow-ai.md)."""

from __future__ import annotations

from dataclasses import dataclass
from importlib.resources import files
from typing import Final, Literal

from neurosphere_core.detections.shadow_ai.known_apps import KnownAiApps

__all__ = [
    "CLOUD_APP_DISCOVERY",
    "CONSENT_GRANTS",
    "IDENTITY_SIGN_INS",
    "SIGNALS",
    "Signal",
    "shipped_known_apps",
]

IDENTITY_SIGN_INS: Final = "identity_sign_ins"
CONSENT_GRANTS: Final = "consent_grants"
CLOUD_APP_DISCOVERY: Final = "cloud_app_discovery"


@dataclass(frozen=True, slots=True)
class Signal:
    name: str
    status: Literal["built", "not_built"]
    note: str


SIGNALS: Final = (
    Signal(IDENTITY_SIGN_INS, "built", "Graph v1.0 sign-in logs, interactive and federated only"),
    Signal(CONSENT_GRANTS, "built", "Graph v1.0 delegated permission grants of known apps"),
    Signal(
        CLOUD_APP_DISCOVERY,
        "not_built",
        "cloud-app discovery: not built (2026-12-19). Defender for Cloud Apps discovered apps are "
        "documented only on Microsoft Graph beta, which Microsoft does not support in production",
    ),
)


def shipped_known_apps() -> KnownAiApps:
    """The dated list shipped in this package (refuses an entry without source and date)."""
    text = (
        files("neurosphere_connector_entra_shadow_ai")
        .joinpath("known_ai_apps.yaml")
        .read_text(encoding="utf-8")
    )
    return KnownAiApps.from_yaml(text)
