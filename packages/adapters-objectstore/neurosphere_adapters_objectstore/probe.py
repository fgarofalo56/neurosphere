"""Startup proof that a store really enforces create-if-absent."""

from __future__ import annotations

import logging
import uuid
from typing import Final

from neurosphere_core.errors import NeuroSphereError
from neurosphere_core.objectstore.ports import ObjectStore
from neurosphere_core.platform.errors import PortUnavailableError

from neurosphere_adapters_objectstore.common import ATOMIC_UNSUPPORTED

__all__ = ["PROBE_PREFIX", "probe_atomic_create"]

PROBE_PREFIX: Final = "_ns-probe/"
_logger = logging.getLogger(__name__)


async def probe_atomic_create(store: ObjectStore) -> None:
    """Create a unique object twice; the second create must be refused and change nothing.

    ``PortUnavailableError`` (``objectstore_atomic_create_unsupported``) otherwise. Other failures
    propagate as they are: the role cannot start either way.
    """
    name = f"{PROBE_PREFIX}{uuid.uuid4().hex}"
    try:
        first = await store.put_if_absent(name, b"first")
        second = await store.put_if_absent(name, b"second")
        intact = await store.get(name) == b"first"
    finally:
        try:
            await store.delete(name)
        except NeuroSphereError as exc:  # must not hide the probe's own result
            _logger.warning(
                "object store probe was not cleaned up",
                extra={"event": "objectstore.probe_cleanup_failed", "reason": exc.reason},
            )
    if not first or second or not intact:
        raise PortUnavailableError(
            ATOMIC_UNSUPPORTED, "the store does not enforce conditional create"
        )
