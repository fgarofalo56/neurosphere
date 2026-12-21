"""``app.state.product_metrics``: the installed product metrics plane (PRP-134 item 5).

Set by ``runtime/builders/product_metrics.py``. When it is absent the routes still answer: the
usage blocks say ``unavailable`` with a reason code (no 503, per the issue 560 convention), and
the acceptance and completeness blocks need nothing from the plane but the data origin.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from fastapi import FastAPI, Request
from neurosphere_core.product_metrics import DataOrigin, UsageStore

__all__ = [
    "STATE_ATTRIBUTE",
    "UNCONFIGURED",
    "ProductMetricsPlane",
    "configure_product_metrics",
    "get_plane",
]

STATE_ATTRIBUTE: Final = "product_metrics"
UNCONFIGURED: Final = "product_metrics_unconfigured"


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class ProductMetricsPlane:
    """``usage`` is ``None`` when usage is off or its store is missing; ``reason`` says why."""

    usage: UsageStore | None
    reason: str | None
    data_origin: DataOrigin
    clock: Callable[[], datetime] = _utc_now


def configure_product_metrics(app: FastAPI, plane: ProductMetricsPlane) -> None:
    setattr(app.state, STATE_ATTRIBUTE, plane)


def get_plane(request: Request) -> ProductMetricsPlane:
    found = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if isinstance(found, ProductMetricsPlane):
        return found
    return ProductMetricsPlane(usage=None, reason=UNCONFIGURED, data_origin="real")
