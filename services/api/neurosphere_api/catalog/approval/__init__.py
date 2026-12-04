"""Catalog approval route registration."""

from neurosphere_api.routers import RouterRegistry

from .router import build_router


def register(registry: RouterRegistry) -> None:
    registry.register("/api/v1/catalog/approvals", build_router())
