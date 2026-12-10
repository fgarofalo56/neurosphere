"""Hub publishers. The edge publishes only through this protocol.

``Publisher`` is the neutral ``EventPublisher`` port; the Event Hubs implementation lives in
``publisher_eventhubs`` and is re-exported lazily from here (PEP 562) so ``from
neurosphere_api.ingest.publisher import EventHubsPublisher`` keeps working.
"""

from __future__ import annotations

import importlib
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from neurosphere_core.payload import HubMessage
from neurosphere_core.platform.ports.events import EventPublisher

if TYPE_CHECKING:
    from neurosphere_api.ingest.publisher_eventhubs import (
        EventHubsPublisher,  # noqa: F401  (typed re-export served by __getattr__)
    )

#: The edge's publisher Protocol is the neutral event-publisher port (same ``publish`` signature).
Publisher = EventPublisher


class InMemoryPublisher:
    """Test double that records what would have been published."""

    def __init__(self) -> None:
        self.messages: list[HubMessage] = []

    async def publish(self, messages: Sequence[HubMessage]) -> None:
        self.messages.extend(messages)


def __getattr__(name: str) -> Any:
    """PEP 562 shim: the Event Hubs implementation loads on first access (PRP-87 item 6)."""
    if name == "EventHubsPublisher":
        return importlib.import_module(
            "neurosphere_api.ingest.publisher_eventhubs"
        ).EventHubsPublisher
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
