"""Wire models of the product metrics routes (PRP-134 item 5).

The blocks are :class:`neurosphere_core.product_metrics.MeasurementBlock`: a measurement with its
numerator, denominator, window, source and "how measured" text, the original PRD figure labelled
as a target, and no pass or fail field.

No ``from __future__ import annotations``: FastAPI inspects these models.
"""

from datetime import datetime

from neurosphere_core.product_metrics import MeasurementBlock
from pydantic import BaseModel, ConfigDict

__all__ = ["CustomerProductMetrics", "DomainProductMetrics"]


class DomainProductMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain_id: str
    generated_at: datetime
    blocks: list[MeasurementBlock]


class CustomerProductMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    min_group: int
    """Groups smaller than this are withheld (``NS_METRICS_MIN_GROUP``)."""
    blocks: list[MeasurementBlock]
