"""Turn whatever a composition hands a worker into an ``EventConsumer`` (PRP-88 item 4).

Neutral: this module names no vendor SDK. Until the composition seam builds port consumers itself
(item 6), a worker may still receive a raw SDK client (any object with ``receive_batch``). It is
wrapped by the provider adapter, loaded by explicit module name on first use so no ``import``
statement here names a provider (same pattern as the API's ``runtime/backends/azure.py``).
"""

from __future__ import annotations

import importlib
from typing import Any, Final

from neurosphere_core.eventstream.ports import EventConsumer

__all__ = ["as_event_consumer"]

_SDK_ADAPTER_MODULE: Final = "neurosphere_core.platform.azure.eventstream"


def as_event_consumer(client: Any) -> EventConsumer:
    """``client`` if it is a port consumer, else an SDK-shaped client wrapped by its adapter."""
    if isinstance(client, EventConsumer):
        return client
    if callable(getattr(client, "receive_batch", None)):
        module = importlib.import_module(_SDK_ADAPTER_MODULE)
        wrapped: EventConsumer = module.EventHubsEventConsumer(client)
        return wrapped
    raise TypeError(f"{type(client).__name__} is neither an EventConsumer nor an SDK-shaped client")
