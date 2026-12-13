"""Control-plane ports on PostgreSQL (HITL, actions, reports...). Empty stub: PRP-91 owns it."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from neurosphere_core.platform.registry import BackendRegistry

__all__ = ["register"]


def register(registry: BackendRegistry) -> None:
    """Registers nothing until PRP-91 fills it: those ports stay ``platform_backend_missing``."""
