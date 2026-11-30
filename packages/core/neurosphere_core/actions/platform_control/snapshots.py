"""Prior-state snapshots: what a rollback restores, kept out of the rollback token (PRP-108).

A rollback token is persisted by the executor as ``ApplyResult.rollback_token``, which is capped
at :data:`~neurosphere_core.actions.platform_control.protocol.ROLLBACK_TOKEN_MAX_CHARS`
characters. A prior record (a capture policy body, every binding's mode, an approval block)
can be larger than that, so a handler writes it here BEFORE its store write and the token only
names the snapshot (:func:`snapshot_key`). A crash between the snapshot and the write leaves a
snapshot whose rollback finds nothing to undo; a crash after the write can still roll back.

:class:`PriorStateStore` is the port; :class:`InMemoryPriorStateStore` is the reference
implementation. A later worker item backs it with Cosmos: the document id is the key and the
partition key is the customer id, ``put`` is a create (an existing id is compared, never
replaced), ``get`` is a point read. Snapshots hold ids, states, modes and policy bodies only
(configuration), never captured content or detector matches.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Final, Protocol, runtime_checkable

from neurosphere_core.actions.platform_control.protocol import (
    INVALID_SNAPSHOT_KEY,
    PRIOR_STATE_CONFLICT,
)
from neurosphere_core.errors import InvalidSchemaError, StaleVersionError

__all__ = [
    "SNAPSHOT_KEY_MAX_CHARS",
    "InMemoryPriorStateStore",
    "JSONValue",
    "PriorStateStore",
    "snapshot_key",
]

#: A JSON value (the payload is stored as JSON; a Cosmos document body in production).
JSONValue = str | int | float | bool | None | list[Any] | dict[str, Any]

#: Cosmos NoSQL limits a document id to 255 characters.
SNAPSHOT_KEY_MAX_CHARS: Final = 255
#: Characters a Cosmos document id cannot hold.
_FORBIDDEN_KEY_CHARS: Final = frozenset("/\\?#")


def snapshot_key(action_kind: str, intent_id: str) -> str:
    """``<action_kind>:<intent_id>``: one snapshot per executed intent and kind."""
    return check_key(f"{action_kind}:{intent_id}")


def check_key(key: str) -> str:
    if (
        not isinstance(key, str)
        or not key
        or len(key) > SNAPSHOT_KEY_MAX_CHARS
        or any(c in _FORBIDDEN_KEY_CHARS for c in key)
    ):
        raise InvalidSchemaError("not a usable snapshot key", reason=INVALID_SNAPSHOT_KEY)
    return key


def _canonical(payload: Mapping[str, JSONValue]) -> str:
    return json.dumps(dict(payload), separators=(",", ":"), sort_keys=True, allow_nan=False)


@runtime_checkable
class PriorStateStore(Protocol):
    """Create-only snapshot store, partitioned by customer."""

    async def put(self, customer_id: str, key: str, payload: Mapping[str, JSONValue]) -> None:
        """Create the snapshot. Putting an identical payload again is a no-op; a different
        payload under an existing key is refused ``stale_version`` reason
        ``prior_state_conflict`` (the target moved between two attempts of one intent)."""
        ...

    async def get(self, customer_id: str, key: str) -> Mapping[str, JSONValue] | None:
        """The snapshot, or ``None`` when there is none for this customer and key."""
        ...


class InMemoryPriorStateStore:
    """Reference :class:`PriorStateStore`: canonical JSON per ``(customer_id, key)``."""

    def __init__(self) -> None:
        self._docs: dict[tuple[str, str], str] = {}

    async def put(self, customer_id: str, key: str, payload: Mapping[str, JSONValue]) -> None:
        doc = _canonical(payload)
        slot = (customer_id, check_key(key))
        existing = self._docs.get(slot)
        if existing is None:
            self._docs[slot] = doc
            return
        if existing != doc:
            raise StaleVersionError(
                "a different prior state is already recorded for this intent",
                reason=PRIOR_STATE_CONFLICT,
            )

    async def get(self, customer_id: str, key: str) -> Mapping[str, JSONValue] | None:
        doc = self._docs.get((customer_id, check_key(key)))
        if doc is None:
            return None
        loaded: dict[str, JSONValue] = json.loads(doc)
        return loaded

    def __len__(self) -> int:
        return len(self._docs)
