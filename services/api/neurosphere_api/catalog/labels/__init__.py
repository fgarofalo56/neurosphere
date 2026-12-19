"""Customer label routes: mappings, unmapped labels and status (PRP-120)."""

from neurosphere_api.catalog.labels.router import ALIAS_PREFIX, PREFIX, build_router, register
from neurosphere_api.catalog.labels.service import label_resolver

__all__ = ["ALIAS_PREFIX", "PREFIX", "build_router", "label_resolver", "register"]
