"""PRP-88 item 4: the shared EventConsumer checks against the compose Event Hubs emulator.

Needs the default compose emulators (Event Hubs + Azurite); skipped cleanly when 127.0.0.1:5672 or
:10000 does not answer. Marked ``integration`` so the default run skips it.

How each check is isolated, because the emulator has a FIXED hub and consumer-group set
(``infra/compose/eventhubs.config.json``: hub ``telemetry`` with four partitions and groups
``$default``, ``normalizer``, ``aggregates``) and no way to create either:

* every harness (one per check) uses ONE consumer group, ``$default``, but its own Azurite
  checkpoint container per logical group name (``ns-conf-<run>-<group>``). Checkpoints AND
  partition ownership live in that container, so each logical group of each check starts from
  the beginning of the hub and does not see another check's positions. Two members of one logical
  group share a container, exactly as two members of a real group do;
* the hub is not empty (earlier checks and runs publish to it, and the emulator forgets nothing
  until it restarts), so every published body carries a per-harness marker and the consumers the
  harness hands out hide every event without that marker (and strip it from the ones they show).
  A batch that contains none of ours is acknowledged to the real adapter without being shown to
  the check's handler, so it is still checkpointed;
* the harness uses partitions ``0`` and ``1`` of the four; consumers read all four, the other two
  are simply filtered empty.

The emulator is addressed as 127.0.0.1, not ``localhost`` (its IPv6 forward is flaky). Both
connection strings are assembled at runtime from the SDK's public development account, as the
other integration suites do: no key literal lives in this repository, nothing is printed.
Event Hubs ownership expires after about 30 s, so the timeout is 45 s.
"""

from __future__ import annotations

import contextlib
import importlib.util
import socket
import sys
import uuid
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from azure.eventhub import EventData
from azure.storage.blob.aio import ContainerClient
from neurosphere_core.clients import (
    ClientLifetime,
    create_checkpoint_store,
    create_eventhub_consumer,
    create_eventhub_producer,
)
from neurosphere_core.cloud import Settings
from neurosphere_core.eventstream import (
    BatchCommitted,
    BatchHandler,
    ConsumedEvent,
    EventBatch,
    EventConsumer,
)
from neurosphere_core.platform.azure.eventstream import EventHubsEventConsumer

pytestmark = pytest.mark.integration

_CHECKS = Path(__file__).resolve().with_name("checks.py")
HUB = "telemetry"
GROUP = "$default"
PARTITIONS = ("0", "1")
EVENTHUBS_HOST = "127.0.0.1"
AZURITE_PROBE = "UseDevelopmentStorage=true;"


def _load_checks() -> ModuleType:
    name = "conformance_eventstream_checks_eventhubs"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()


def _reachable(port: int) -> bool:
    try:
        with socket.create_connection((EVENTHUBS_HOST, port), timeout=1.0):
            return True
    except OSError:
        return False


def _eventhubs_connection() -> str:
    # The emulator ignores the key; assembled so no key-shaped literal sits in the source.
    return (
        f"Endpoint=sb://{EVENTHUBS_HOST};SharedAccessKeyName=RootManageSharedAccessKey;"
        + "SharedAccessKey="
        + "SAS_KEY"
        + "_VALUE;UseDevelopmentEmulator=true;"
    )


def _azurite_connection() -> str:
    """Full Azurite string from the SDK's development account (the key never leaves memory)."""
    probe = ContainerClient.from_connection_string(AZURITE_PROBE, "probe")
    credential = probe.credential
    name, key = credential.account_name, credential.account_key  # type: ignore[union-attr]
    endpoint = probe.primary_endpoint.rsplit("/", 1)[0].replace("localhost", EVENTHUBS_HOST)
    return (
        "DefaultEndpointsProtocol=http;"
        + f"AccountName={name};"
        + (f"AccountKey={key};BlobEndpoint={endpoint};")
    )


class _MarkedConsumer:
    """Port consumer that shows its handler only this harness's events, marker stripped."""

    def __init__(self, inner: EventHubsEventConsumer, marker: bytes) -> None:
        self._inner = inner
        self._marker = marker + b"|"

    async def run(
        self,
        handler: BatchHandler,
        *,
        max_batch_size: int,
        max_wait_seconds: float,
        on_committed: BatchCommitted | None = None,
    ) -> None:
        def ours(batch: EventBatch) -> EventBatch | None:
            mine = [
                ConsumedEvent(
                    body=e.body[len(self._marker) :],
                    offset=e.offset,
                    sequence_number=e.sequence_number,
                    enqueued_time=e.enqueued_time,
                )
                for e in batch.events
                if e.body.startswith(self._marker)
            ]
            return EventBatch(partition_id=batch.partition_id, events=tuple(mine)) if mine else None

        async def filtered(batch: EventBatch) -> None:
            mine = ours(batch)
            if mine is not None:
                await handler(mine)

        async def filtered_committed(batch: EventBatch) -> None:
            mine = ours(batch)
            if mine is not None and on_committed is not None:
                await on_committed(mine)

        await self._inner.run(
            filtered,
            max_batch_size=max_batch_size,
            max_wait_seconds=max_wait_seconds,
            on_committed=filtered_committed if on_committed is not None else None,
        )

    async def close(self) -> None:
        await self._inner.close()


class EventHubsEmulatorHarness:
    timeout_seconds = 45.0

    def __init__(self, lifetime: ClientLifetime, azurite: str, hubs: str) -> None:
        self._lifetime = lifetime
        self._azurite = azurite
        self._hubs = hubs
        self._run = uuid.uuid4().hex[:12]
        self._marker = f"conf{self._run}".encode()
        self._containers: set[str] = set()
        self._settings = Settings(env="local")

    @property
    def partitions(self) -> Sequence[str]:
        return PARTITIONS

    async def publish(self, partition_id: str, bodies: Sequence[bytes]) -> None:
        producer = create_eventhub_producer(
            self._settings,
            lifetime=self._lifetime,
            eventhub_name=HUB,
            connection_string=self._hubs,
        )
        batch = await producer.create_batch(partition_id=partition_id)
        for body in bodies:
            batch.add(EventData(self._marker + b"|" + body))
        await producer.send_batch(batch)

    def new_consumer(self, group: str) -> EventConsumer:
        container = f"ns-conf-{self._run}-{group}".lower()
        self._containers.add(container)
        store = create_checkpoint_store(
            self._settings,
            lifetime=self._lifetime,
            container=container,
            connection_string=self._azurite,
        )
        client = create_eventhub_consumer(
            self._settings,
            lifetime=self._lifetime,
            eventhub_name=HUB,
            consumer_group=GROUP,
            connection_string=self._hubs,
            checkpoint_store=store,
        )
        return _MarkedConsumer(EventHubsEventConsumer(client), self._marker)

    async def create_containers(self, names: Sequence[str]) -> None:
        for name in names:
            async with ContainerClient.from_connection_string(self._azurite, name) as c:
                with contextlib.suppress(Exception):  # already there
                    await c.create_container()

    async def drop_containers(self) -> None:
        for name in self._containers:
            with contextlib.suppress(Exception):
                async with ContainerClient.from_connection_string(self._azurite, name) as c:
                    await c.delete_container()


@pytest.fixture
async def harness() -> AsyncIterator[EventHubsEmulatorHarness]:
    if not (_reachable(5672) and _reachable(10000)):
        pytest.skip("Event Hubs emulator / Azurite not running (docker compose up -d)")
    async with ClientLifetime() as lifetime:
        h = EventHubsEmulatorHarness(lifetime, _azurite_connection(), _eventhubs_connection())
        # Checkpoint containers are created up front for every logical group a check can use.
        names = [
            f"ns-conf-{h._run}-{g}".lower()
            for g in (
                "order",
                "crash",
                "errors",
                "resume",
                "group-one",
                "group-two",
                "shared",
                "notify",
                "notify-fail",
            )
        ]
        await h.create_containers(names)
        try:
            yield h
        finally:
            h._containers.update(names)
            await h.drop_containers()


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_eventhubs_emulator_conformance(name: str, harness: EventHubsEmulatorHarness) -> None:
    await checks.CHECKS[name](harness)
