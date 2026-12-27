"""Startup proof that a store really enforces create-if-absent."""

from __future__ import annotations

import logging
import uuid
from typing import Final

from neurosphere_core.errors import NeuroSphereError
from neurosphere_core.objectstore.ports import ObjectStore
from neurosphere_core.platform.errors import PortUnavailableError

from neurosphere_adapters_objectstore.common import ATOMIC_UNSUPPORTED, transient

__all__ = ["PROBE_PREFIX", "probe_atomic_create"]

PROBE_PREFIX: Final = "_ns-probe/"
PROBE_ATTEMPTS: Final = 3
_logger = logging.getLogger(__name__)


async def _discard(store: ObjectStore, name: str) -> None:
    try:
        await store.delete(name)
    except NeuroSphereError as exc:  # must not hide the probe's own result
        _logger.warning(
            "object store probe was not cleaned up",
            extra={"event": "objectstore.probe_cleanup_failed", "reason": exc.reason},
        )


async def _create_probe_object(store: ObjectStore) -> str:
    """The name of a new object holding ``first``.

    A refused first create says nothing about the store: a lost reply, retried by the SDK, is
    refused by its own object. So try another name, then report the store as unavailable.
    """
    for _ in range(PROBE_ATTEMPTS):
        name = f"{PROBE_PREFIX}{uuid.uuid4().hex}"
        if await store.put_if_absent(name, b"first"):
            return name
        await _discard(store, name)
    raise transient()


async def probe_atomic_create(store: ObjectStore) -> None:
    """Create a unique object twice; the second create must be refused and change nothing.

    ``PortUnavailableError`` (``objectstore_atomic_create_unsupported``) only when the second
    create succeeded or changed the bytes. Other failures propagate as they are: the role cannot
    start either way. Nothing is deleted when the first create raised.
    """
    name = await _create_probe_object(store)
    try:
        second = await store.put_if_absent(name, b"second")
        intact = await store.get(name) == b"first"
    finally:
        await _discard(store, name)
    if second or not intact:
        raise PortUnavailableError(
            ATOMIC_UNSUPPORTED, "the store does not enforce conditional create"
        )
