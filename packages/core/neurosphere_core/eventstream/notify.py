"""Shared ``on_committed`` delivery for ``EventConsumer`` implementations (PRP-88 item 4b)."""

from __future__ import annotations

import logging

from neurosphere_core.eventstream.ports import BatchCommitted, EventBatch

__all__ = ["notify_committed"]

logger = logging.getLogger("neurosphere.core.eventstream")


async def notify_committed(callback: BatchCommitted | None, batch: EventBatch) -> None:
    """Await ``callback(batch)`` after a commit; a failing callback is logged, never raised.

    The batch is already committed, so an error here must not redeliver it or end ``run``.
    Cancellation still propagates (``CancelledError`` is not an ``Exception``).
    """
    if callback is None:
        return
    try:
        await callback(batch)
    except Exception:
        logger.exception(
            "on_committed callback failed; the batch stays committed",
            extra={
                "event": "eventstream.on_committed_failed",
                "partition_id": batch.partition_id,
            },
        )
