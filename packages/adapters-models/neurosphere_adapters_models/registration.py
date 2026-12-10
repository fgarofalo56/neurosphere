"""Entry-point registration for the models adapters."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from neurosphere_core.platform.registry import BackendRegistry

__all__ = ["register"]


def register(registry: BackendRegistry) -> None:
    """Register the models backends. Stub: registers nothing until PRP-95 fills it."""
    del registry
