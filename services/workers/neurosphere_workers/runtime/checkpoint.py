"""Checkpoint abstraction (PRP-05 C9).

Rule: a checkpoint advances only after the batch it covers was durably accepted or
quarantined. The blob-backed implementation arrives with PRP-07; this module owns only the
protocol and an in-memory implementation for tests. The Cosmos-backed store the supervised
roles use lives in ``checkpoint_cosmos`` (PRP-88 item 5; the old name still resolves here
through a lazy shim). The blob-backed one is the Event Hubs consumer's own.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any, Final, Protocol, runtime_checkable

from neurosphere_workers.runtime.checkpoint_common import (  # noqa: F401
    _runtime_checkpoint_id,  # pyright: ignore[reportPrivateUsage]
)

if TYPE_CHECKING:
    from neurosphere_workers.runtime.checkpoint_cosmos import (  # noqa: F401
        CosmosRuntimeCheckpointStore,
    )

_MOVED: Final = frozenset({"CosmosRuntimeCheckpointStore"})


@runtime_checkable
class CheckpointStore(Protocol):
    """Per-partition-key checkpoint persistence."""

    async def get(self, partition_key: str) -> str | None:
        """Return the last committed checkpoint, or ``None`` if none exists."""
        raise NotImplementedError

    async def commit(self, partition_key: str, checkpoint: str) -> None:
        """Durably record ``checkpoint``; must not return before it is durable."""
        raise NotImplementedError


class InMemoryCheckpointStore:
    """Process-local store; instance state only (no module globals)."""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}
        self.commit_count = 0

    async def get(self, partition_key: str) -> str | None:
        return self._values.get(partition_key)

    async def commit(self, partition_key: str, checkpoint: str) -> None:
        self._values[partition_key] = checkpoint
        self.commit_count += 1


def __getattr__(name: str) -> Any:
    """PEP 562 shim: the moved Cosmos store loads on first access (PRP-88 item 5)."""
    if name in _MOVED:
        return getattr(importlib.import_module(__name__ + "_cosmos"), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
