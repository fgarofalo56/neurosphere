"""SIEM export hook: redacted audit events to pluggable sinks.

Records are already metadata-only (guarded at seal), but export is an external transmission,
so every event is redacted again here as defence in depth: the PRP-05 redaction filter
(bearer tokens, connection-string secrets, sensitive keys) plus audit-specific scrubbing of
JWTs, e-mail addresses / UPNs and GUID-shaped values outside server-assigned id fields, and
the internal ``snapshot_ref`` storage pointer is withheld.

Export runs after the record is durable. A failing sink is logged (sink name and audit id
only) and never fails the append: the audit store, not the SIEM, is the system of record.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, Any, Final, Protocol

from neurosphere_contracts.audit.v1.audit_record import AuditRecord

from neurosphere_core.audit.content_guard import GUID
from neurosphere_core.audit.siem_health import (
    REASON_EVENT_BUILD_FAILED,
    SiemSinkHealth,
    failure_reason,
)
from neurosphere_core.classification import text_rules
from neurosphere_core.observability import REDACTED, redact_value
from neurosphere_core.observability.redaction import mask_credentials, mask_named_fields

SIEM_EVENT_TYPE: Final = "neurosphere.audit.v1"

_ID_FIELDS: Final = frozenset({"audit_id", "intent_id"})
_WITHHELD_FIELDS: Final = frozenset({"snapshot_ref"})

_log = logging.getLogger(__name__)


def _scrub_text(text: str) -> str:
    text = text_rules.replace_spans(text, text_rules.jwt_spans(text), REDACTED)
    text = text_rules.replace_spans(text, text_rules.email_spans(text), REDACTED)
    text = GUID.sub(REDACTED, text)
    # Last: the URL rule masks userinfo up to the ``@``, and an address rule that ran after it
    # would no longer see (and mask) the host.
    return mask_credentials(text)


def _scrub(value: Any, key: str | None = None) -> Any:
    if key in _WITHHELD_FIELDS and value is not None:
        return REDACTED
    if isinstance(value, Mapping):
        return {str(k): _scrub(v, str(k)) for k, v in value.items()}  # pyright: ignore[reportUnknownVariableType]
    if isinstance(value, list):
        return [_scrub(v) for v in value]  # pyright: ignore[reportUnknownVariableType]
    if isinstance(value, str) and key not in _ID_FIELDS:
        return _scrub_text(value)
    return value


def to_siem_event(record: AuditRecord) -> dict[str, Any]:
    """Redacted, flat-enough JSON event for a SIEM. Hashes are kept for chain correlation."""
    document = redact_value(record.model_dump(mode="json"), text_rule=mask_named_fields)
    event = _scrub(document)
    return {"event_type": SIEM_EVENT_TYPE, "record": event}


class SiemSink(Protocol):
    """Destination for redacted audit events (Sentinel, Splunk, syslog... implement this)."""

    name: str

    async def emit(self, event: Mapping[str, Any]) -> None:
        """Deliver one already-redacted event."""
        ...


def to_siem_signal(event_type: str, fields: Mapping[str, Any]) -> dict[str, Any]:
    """A redacted non-record SIEM event (for example an unauthenticated request, PRP-40 item 5).

    ``fields`` is metadata only; it is redacted and scrubbed exactly like a record.
    """
    document = redact_value(dict(fields), text_rule=mask_named_fields)
    return {"event_type": event_type, "signal": _scrub(document)}


class SiemExporter:
    """Fans each record out to every sink. Never raises.

    Building the event happens inside the guarded block too (PRP-06 review): a record the
    redactor cannot serialise is a counted export failure, never a failed append. Every outcome
    is reported to the optional :class:`~neurosphere_core.audit.siem_health.SiemSinkHealth`.
    """

    def __init__(
        self,
        sinks: Sequence[SiemSink],
        *,
        logger: logging.Logger | None = None,
        health: SiemSinkHealth | None = None,
    ) -> None:
        self._sinks = tuple(sinks)
        self._log = logger or _log
        self.health = health
        self.failures = 0

    def _failed(self, sink: str, reason: str, audit_id: str | None) -> None:
        self.failures += 1
        if self.health is not None:
            self.health.record_failure(reason)
        self._log.warning(
            "siem sink failed", extra={"sink": sink, "audit_id": audit_id, "siem_reason": reason}
        )

    async def export(self, record: AuditRecord) -> None:
        audit_id = record.audit_id.root
        try:
            event = to_siem_event(record)
        except Exception:  # never fail the append: count it and move on
            self._failed("*", REASON_EVENT_BUILD_FAILED, audit_id)
            return
        await self._fan_out(event, audit_id)

    async def export_signal(self, event_type: str, fields: Mapping[str, Any]) -> None:
        """Send a redacted non-record event (see :func:`to_siem_signal`). Never raises."""
        try:
            event = to_siem_signal(event_type, fields)
        except Exception:
            self._failed("*", REASON_EVENT_BUILD_FAILED, None)
            return
        await self._fan_out(event, None)

    async def _fan_out(self, event: Mapping[str, Any], audit_id: str | None) -> None:
        for sink in self._sinks:
            try:
                await sink.emit(event)
            except Exception as exc:  # a sink must never block or fail the audit append
                self._failed(sink.name, failure_reason(exc), audit_id)
            else:
                if self.health is not None:
                    self.health.record_success()


def _line(event: Mapping[str, Any]) -> str:
    return json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"


class JsonLinesFileSink:
    """Reference sink: append one JSON object per line to a local file."""

    def __init__(self, path: Path, *, name: str = "jsonl-file") -> None:
        self.name = name
        self._path = path

    def _append(self, line: str) -> None:
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(line)

    async def emit(self, event: Mapping[str, Any]) -> None:
        await asyncio.to_thread(self._append, _line(event))


class StdoutSink:
    """Reference sink: one JSON object per line on stdout (or an injected stream)."""

    def __init__(self, stream: IO[str] | None = None, *, name: str = "stdout") -> None:
        self.name = name
        self._stream = stream

    async def emit(self, event: Mapping[str, Any]) -> None:
        stream = self._stream if self._stream is not None else sys.stdout
        stream.write(_line(event))
        stream.flush()
