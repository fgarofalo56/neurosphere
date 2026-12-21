"""Product success-metric API (PRP-134): routes under ``/api/v1/metrics/product``."""

from neurosphere_api.metrics.product.dependencies import (
    STATE_ATTRIBUTE,
    ProductMetricsPlane,
    configure_product_metrics,
)
from neurosphere_api.metrics.product.router import PREFIX, build_router, register

__all__ = [
    "PREFIX",
    "STATE_ATTRIBUTE",
    "ProductMetricsPlane",
    "build_router",
    "configure_product_metrics",
    "register",
]
