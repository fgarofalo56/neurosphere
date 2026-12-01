"""Undeclared agents and registration completeness API (PRP-76 item 4).

``GET /api/v1/catalog/undeclared-agents`` and ``GET /api/v1/catalog/completeness`` (aliases
``/catalog/...``): bounded reads over drafts the telemetry projection already created and over
active agents. No job, no writes.
"""

from neurosphere_api.catalog.undeclared.router import (
    COMPLETENESS_ALIAS_PREFIX,
    COMPLETENESS_PREFIX,
    UNDECLARED_ALIAS_PREFIX,
    UNDECLARED_PREFIX,
    build_completeness_router,
    build_undeclared_router,
    register,
)

__all__ = [
    "COMPLETENESS_ALIAS_PREFIX",
    "COMPLETENESS_PREFIX",
    "UNDECLARED_ALIAS_PREFIX",
    "UNDECLARED_PREFIX",
    "build_completeness_router",
    "build_undeclared_router",
    "register",
]
