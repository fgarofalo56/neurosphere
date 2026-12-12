"""Platform-port errors. Neutral: adapters translate vendor exceptions into these."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from neurosphere_core.errors.taxonomy import (
    CapabilityUnavailableError,
    NeuroSphereError,
    StaleVersionError,
)

__all__ = ["AlreadyExistsError", "ErrorTranslator", "PortUnavailableError"]


class AlreadyExistsError(StaleVersionError):
    """A document create hit an existing id (409; closest taxonomy member, same wire code)."""

    def __init__(self, detail: str | None = None) -> None:
        super().__init__(detail, reason="already_exists")


class PortUnavailableError(CapabilityUnavailableError):
    """No backend serves a port on the selected platform; ``reason`` is a machine code."""


@runtime_checkable
class ErrorTranslator(Protocol):
    def translate(self, exc: BaseException) -> NeuroSphereError | None:
        """Map a vendor exception to the taxonomy, or ``None`` when it is not recognised."""
        ...
