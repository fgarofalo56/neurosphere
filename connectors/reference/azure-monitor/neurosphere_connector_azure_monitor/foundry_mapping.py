"""Map Foundry request-log rows (``FOUNDRY_REQUESTS``) to ``TelemetryEvent``.

One row is one model call: model, tokens, duration and HTTP status, with no message content and no
caller identity. The service can write the same call more than once, so ``event_id`` is built from
the correlation id alone and the ingestion pipeline keeps the first copy.

The log names no agent, trace or span, so those stay empty: these events feed latency, error and
per-model token figures, never a trace replay.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Final, Literal

from neurosphere_contracts.telemetry.v1.telemetry_event import TelemetryEvent
from pydantic import ValidationError

from neurosphere_connector_azure_monitor.genai_mapping import (
    GenAiRowSkipped,
    _count,  # pyright: ignore[reportPrivateUsage]
    _duration_ms,  # pyright: ignore[reportPrivateUsage]
    _text,  # pyright: ignore[reportPrivateUsage]
    _time,  # pyright: ignore[reportPrivateUsage]
)

__all__ = ["map_foundry_request_row"]

_SCHEMA_VERSION: Final = "1.0.0"
_GUID: Final = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
_DATED_VERSION: Final = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})T00:00:00(?:\.0+)?Z")
#: Model families the price snapshots list under ``azure_openai``. Foundry also serves other
#: vendors' models; those keep the platform's name, so no OpenAI price is ever applied to them.
_OPENAI_MODEL: Final = re.compile(r"(?:gpt-|o[0-9]|text-embedding-)", re.IGNORECASE)


def _outcome(status: int | None) -> Literal["success", "error", "timeout", "unknown"]:
    if status is None or not 100 <= status <= 599:
        return "unknown"
    if status == 408:
        return "timeout"
    return "success" if status < 400 else "error"


def map_foundry_request_row(
    row: Mapping[str, Any],
    *,
    cloud: Literal["commercial", "government"],
    customer_id: str,
    source_id: str,
    domain_id: str | None = None,
) -> TelemetryEvent:
    """Map one row; raise ``GenAiRowSkipped`` (with a reason code) when it is unusable."""
    model = _text(row, "ModelName")
    if model is None:
        raise GenAiRowSkipped("no_model")
    correlation = (_text(row, "CorrelationId") or "").lower()
    if not _GUID.fullmatch(correlation):
        raise GenAiRowSkipped("bad_ids")
    version = _text(row, "ModelVersion")
    dated = _DATED_VERSION.fullmatch(version) if version else None
    tokens = {
        "input": _count(row.get("PromptTokens")),
        "output": _count(row.get("CompletionTokens")),
    }
    data: dict[str, Any] = {
        "schema_version": _SCHEMA_VERSION,
        "event_id": f"foundry:{correlation}",
        "event_time": _time(row),
        "cloud": cloud,
        "customer_id": customer_id,
        "domain_id": domain_id or None,
        "source_id": source_id,
        "request_id": correlation,
        "span_kind": "model_call",
        "provider": "azure_openai" if _OPENAI_MODEL.match(model) else "microsoft_foundry",
        "model": model,
        "model_version": dated.group(1) if dated else version,
        "outcome": _outcome(_count(row.get("HttpStatus"))),
        "duration_ms": _duration_ms(row.get("DurationMs")),
        "token_breakdown": tokens if any(v is not None for v in tokens.values()) else None,
    }
    try:
        return TelemetryEvent.model_validate(data)
    except ValidationError as exc:
        raise GenAiRowSkipped("invalid_event") from exc
