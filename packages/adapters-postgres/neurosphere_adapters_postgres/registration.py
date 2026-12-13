"""Entry-point registration for the postgres adapters.

``register`` is the one entry point for the API and the workers: worker-only ports are registered
on the same registry under their string values. Nothing here, and nothing ``register`` calls,
imports ``asyncpg``; each factory imports its store when a port is built.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from neurosphere_adapters_postgres.registry import controlplane, dataplane, foundation

if TYPE_CHECKING:
    from neurosphere_core.platform.registry import BackendRegistry

__all__ = ["register"]


def register(registry: BackendRegistry) -> None:
    """Register the PostgreSQL backends of every target that has no Cosmos DB."""
    foundation.register(registry)
    dataplane.register(registry)
    controlplane.register(registry)
