"""Which price lists behind a cost result are synthetic, read from the price snapshot store.

A price version id is its snapshot id. The flag is resolved at read time, so aggregates already
stored need no rewrite.
"""

import asyncio
import logging
from typing import Final

from neurosphere_core.aggregates import CostPoint, QueryResult
from neurosphere_core.pricing import PriceSnapshotStore

__all__ = ["synthetic_flags"]

_log: Final = logging.getLogger("neurosphere_api.dashboards")


async def synthetic_flags(store: PriceSnapshotStore | None, result: QueryResult) -> dict[str, bool]:
    """``{price version id: synthetic}`` for the ids in ``result`` that the store knows.

    An id missing from the answer is unknown: no store, no snapshot, or a failed read. A failed
    read never fails the dashboard.
    """
    if store is None:
        return {}
    ids = sorted(
        {
            ref.id
            for series in result.series
            for point in series.points
            if isinstance(point, CostPoint)
            for ref in point.price_versions
        }
    )
    found: dict[str, bool] = {}
    for snapshot_id in ids:
        try:
            snapshot = await asyncio.to_thread(store.get, snapshot_id)
        except Exception as exc:
            _log.warning(
                "price snapshot not read",
                extra={"event": "dashboards.price_flag_unread", "error": type(exc).__name__},
            )
            continue
        if snapshot is not None:
            found[snapshot_id] = snapshot.synthetic
    return found
