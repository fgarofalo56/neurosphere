"""Estate coverage API (PRP-117 item 4): ``GET /api/v1/admin/sources/coverage``.

What each installed connector covers and how fresh it is: every installed descriptor (so a
scaffold with no stored config still appears) merged with the stored ``connector_status``
documents of the caller's customer. See ``router`` and ``service``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from neurosphere_api.admin.sources.coverage.service import (
    STATE_ATTRIBUTE,
    CoveragePlane,
    configure_coverage,
)

if TYPE_CHECKING:
    from neurosphere_api.routers import RouterRegistry

__all__ = ["STATE_ATTRIBUTE", "CoveragePlane", "configure_coverage", "register"]


def register(registry: RouterRegistry) -> None:
    """Router-registry hook (``neurosphere_api/routers.py``)."""
    from neurosphere_api.admin.sources.coverage.router import PREFIX, build_router

    registry.register(PREFIX, build_router())
