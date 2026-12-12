"""Cosmos-backed runtime checkpoint store (PRP-88 item 5 split from ``checkpoint``)."""

from __future__ import annotations

from typing import Any

from azure.cosmos.exceptions import CosmosResourceNotFoundError
from neurosphere_core.clients import translating

from neurosphere_workers.runtime.checkpoint_common import (
    _runtime_checkpoint_id,  # pyright: ignore[reportPrivateUsage]
)

__all__ = ["CosmosRuntimeCheckpointStore"]


class CosmosRuntimeCheckpointStore:
    """Durable :class:`CheckpointStore` for the supervised roles (one customer's partition).

    Reuses the existing ``outbox-checkpoints`` container (partition key ``/customer_id``), so no
    new container or Bicep change is needed. ``commit`` returns only after Cosmos accepted the
    upsert; a failed write raises and the runner's checkpoint stays at its prior value.
    """

    def __init__(self, container: Any, *, customer_id: str) -> None:
        self._container = container
        self._customer = customer_id

    async def get(self, partition_key: str) -> str | None:
        with translating():
            try:
                doc = await self._container.read_item(
                    item=_runtime_checkpoint_id(partition_key), partition_key=self._customer
                )
            except CosmosResourceNotFoundError:
                return None
        return str(doc["checkpoint"])

    async def commit(self, partition_key: str, checkpoint: str) -> None:
        body = {
            "id": _runtime_checkpoint_id(partition_key),
            "customer_id": self._customer,
            "kind": "runtime_checkpoint",
            "worker": partition_key,
            "checkpoint": checkpoint,
        }
        with translating():
            await self._container.upsert_item(body=body)
