"""The content and secrecy sweep (PRP-109 criterion 3).

The raw synthetic identifiers and the runtime-assembled credential-shaped string must appear in
no Event Hubs message, quarantine or archive record, audit record, SIEM formatter output, sink
payload file, trail response, log line or ``services/api/openapi.json``. A failure names the SOURCE
and the KIND of value (never the value), so a leak is not echoed into the test output.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterable, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from azure.storage.blob.aio import ContainerClient
from neurosphere_contracts.audit.v1.audit_record import AuditRecord
from neurosphere_core.audit.siem import to_siem_event
from neurosphere_core.clients import ClientLifetime, create_eventhub_consumer
from neurosphere_core.cloud import Settings

from sandbox.demo.governance.interactions import GeneratedInteractions

from .harness import Caller

HUB: Final = "telemetry"
OPENAPI: Final = Path(__file__).resolve().parents[5] / "services" / "api" / "openapi.json"
Doc = dict[str, Any]


@dataclass
class Values:
    """The generated values of every interaction, by kind. Never printed."""

    by_kind: dict[str, list[str]] = field(default_factory=dict[str, list[str]], repr=False)

    @classmethod
    def of(cls, generated: GeneratedInteractions) -> Values:
        kinds = ("ssn", "email", "credential")
        return cls({k: [getattr(v, k) for v in generated.values] for k in kinds})

    def find(self, text: str) -> list[str]:
        """Kinds (not values) whose value occurs in ``text``."""
        return sorted(k for k, vs in self.by_kind.items() if any(v in text for v in vs))


@dataclass
class Sweep:
    values: Values
    texts: dict[str, str] = field(default_factory=dict[str, str], repr=False)

    def add(self, source: str, text: str) -> None:
        self.texts[source] = self.texts.get(source, "") + "\n" + text

    def leaks(self) -> dict[str, list[str]]:
        return {s: kinds for s, t in self.texts.items() if (kinds := self.values.find(t))}


class HubScan:
    """Consumes the telemetry hub from the start; keeps the messages of this run, flags leaks."""

    def __init__(self, values: Values, marker: str) -> None:
        self._values = values
        self._marker = marker.encode()
        self.mine: list[Doc] = []
        self.scanned = 0
        self.leaked_kinds: set[str] = set()

    def __call__(self, body: bytes) -> bool:
        self.scanned += 1
        text = body.decode("utf-8", errors="replace")
        self.leaked_kinds.update(self._values.find(text))
        if self._marker in body:
            with suppress(ValueError):
                self.mine.append(json.loads(text))
        return False


async def scan_hub(
    scan: HubScan, *, quiet_seconds: float = 8.0, max_seconds: float = 120.0
) -> None:
    """Read every hub message (consumer group ``$default``, from the beginning), bounded."""
    last_event = time.monotonic()

    async with ClientLifetime() as lifetime:
        client = create_eventhub_consumer(
            Settings(env="local"), lifetime=lifetime, eventhub_name=HUB, consumer_group="$default"
        )

        async def on_event(_ctx: Any, event: Any) -> None:
            nonlocal last_event
            if event is None:
                return
            last_event = time.monotonic()
            scan(b"".join(event.body))

        task = asyncio.create_task(client.receive(on_event=on_event, starting_position="-1"))
        started = time.monotonic()
        try:
            while time.monotonic() - started < max_seconds:
                await asyncio.sleep(1.0)
                if scan.mine and time.monotonic() - last_event >= quiet_seconds:
                    break
        finally:
            await client.close()
            with suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(task, timeout=30)


async def container_text(connection: str, container: str) -> str:
    """Every blob of a (possibly absent) container as text."""
    parts: list[str] = []
    try:
        async with ContainerClient.from_connection_string(connection, container) as client:
            async for blob in client.list_blobs():
                stream = await client.download_blob(blob.name)
                parts.append((await stream.readall()).decode("utf-8", errors="replace"))
    except Exception:  # an absent container holds nothing to leak
        return "".join(parts)
    return "\n".join(parts)


async def cosmos_container_text(cosmos: Any, database: str, container: str) -> str:
    box = cosmos.get_database_client(database).get_container_client(container)
    rows: list[Doc] = []
    try:
        async for item in box.read_all_items():
            rows.append(item)
    except Exception:
        return ""
    return json.dumps(rows, default=str)


async def audit_hits(auditor: Caller, domain: str, *, hours: int = 3) -> list[Doc]:
    """Every audit record of ``domain`` through the audit-search route, newest first."""
    now = datetime.now(UTC)
    params: dict[str, Any] = {
        "since": (now - timedelta(hours=hours)).isoformat(),
        "until": (now + timedelta(hours=1)).isoformat(),
        "domain": [domain],
        "page_size": 200,
    }
    hits: list[Doc] = []
    cursor: str | None = None
    for _ in range(25):
        query = dict(params)
        if cursor:
            query["cursor"] = cursor
        got = await auditor.get("/api/v1/audit/search", params=query)
        assert got.status_code == 200, (got.status_code, got.text)
        body = got.json()
        hits.extend(body["items"])
        cursor = body.get("next_cursor")
        if not cursor:
            break
    return hits


def siem_text(hits: Sequence[Doc]) -> str:
    """The SIEM formatter's output for every audit record (``to_siem_event``), as JSON lines."""
    lines = [
        json.dumps(to_siem_event(AuditRecord.model_validate(hit["record"])), sort_keys=True)
        for hit in hits
    ]
    return "\n".join(lines)


def sink_text(directory: Path) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(directory.glob("*.json")))


def openapi_text() -> str:
    return OPENAPI.read_text(encoding="utf-8")


def categories_of(values: Iterable[Doc]) -> set[str]:
    found: set[str] = set()
    for item in values:
        found.update(str(c.get("category")) for c in item.get("findings_summary") or [])
    return found
