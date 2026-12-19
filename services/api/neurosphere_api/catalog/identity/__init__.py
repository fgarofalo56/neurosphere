"""Catalog identity routes: declare run-as identities and read entitlements (PRP-118)."""

from neurosphere_api.catalog.identity.router import ALIAS_PREFIX, PREFIX, build_router, register

__all__ = ["ALIAS_PREFIX", "PREFIX", "build_router", "register"]
