"""Gateway message content on its way from the connector to the ingest edge (PRP-111 item 5).

Pure helpers for :mod:`.poller`: the capture scope one gateway was given, the credentials-only
redaction and the ``ContentEnvelope`` document. The edge applies the full capture policy
(dictionaries, kept categories, stored size); here only credentials are removed, so that none
leaves this process.

Order matters. Detection runs on the whole text the connector kept, BEFORE the size cut, so a
credential that straddles the cut is found whole, and a cut never falls inside a placeholder. When
the connector itself cut a message, its last ``TRUNCATION_GUARD_CHARS`` characters may hold the
front half of a credential no detector recognises, so they are not sent. The edge drops that many
characters from the end of every part flagged ``truncated``, so a part cut here is sent with that
much more than the policy stores.

Every text here is secret-grade: nothing logs, and nothing raises with a value.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from typing import Any, Final, Literal, Protocol, runtime_checkable

from neurosphere_connector_azure_monitor import (
    CaptureAuthorization,
    GatewayContent,
    GatewayContentResult,
)
from neurosphere_core.classification import (
    CREDENTIAL_CATEGORIES,
    PLACEHOLDER_RE,
    DetectorSet,
    PartKind,
    Redacted,
    RedactionConfig,
    default_detector_set,
    redact,
)
from neurosphere_core.interactions.capture import MAX_PART_CHARS, TRUNCATION_GUARD_CHARS

__all__ = [
    "REASON_GOVERNMENT_UNVERIFIED",
    "CaptureScope",
    "CaptureTally",
    "GatewayContentPort",
    "NotSent",
    "content_envelope",
    "scope_from_answer",
    "trace_id_for",
]

#: Same code as the connector's own refusal.
REASON_GOVERNMENT_UNVERIFIED: Final = "apim_llm_content_government_unverified"

_ENVELOPE_SCHEMA_VERSION: Final = "1.2.0"
#: Controls the ``ContentEnvelope`` pattern forbids, and lone surrogates (not valid UTF-8).
_CONTROL: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SURROGATE: Final = re.compile(r"[\ud800-\udfff]")
_REPLACEMENT_CHAR: Final = chr(0xFFFD)
_GUID: Final = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
_ZERO_TRACE: Final = "0" * 32
#: The engine redacts credential categories and ``always_redact`` detectors whatever the mode is.
_CREDENTIALS_ONLY: Final = RedactionConfig(default_mode="keep")

#: Why an exchange has no envelope: redaction failed, or no authorised text was left.
NotSent = Literal["redaction_failed", "empty"]


@runtime_checkable
class GatewayContentPort(Protocol):
    """Optional side of a ``MonitorPort``: a connector that can read message content."""

    async def read_gateway_content(
        self,
        workspace_id: str,
        authorization: CaptureAuthorization,
        *,
        start: datetime,
        end: datetime,
    ) -> GatewayContentResult: ...


@dataclass(slots=True)
class CaptureTally:
    """Counts of one tick. Integers only: this is all that is ever logged about content."""

    scope_allowed: int = 0
    scope_denied: int = 0
    #: No usable answer (request failed or malformed); treated as denied.
    scope_failed: int = 0
    content_read: int = 0
    content_read_failed: int = 0
    content_read_partial: int = 0
    #: Content posts the edge accepted, and those it says it captured.
    content_posted: int = 0
    captured: int = 0
    #: Exchanges whose content was read but whose event was sent without it, for any reason.
    fallback: int = 0
    redaction_failed: int = 0
    #: Metadata only, by reason: the edge answered 429 to this exchange's content post; content
    #: had stopped earlier in the tick after such a 429; the tick's content deadline had passed.
    metadata_only_rate_limited: int = 0
    metadata_only_stopped: int = 0
    metadata_only_deadline: int = 0
    #: Content posts that ended in a network error or timeout: the edge may have stored the
    #: content, and the event is sent again without it (the pipeline keeps the first to land).
    content_post_ambiguous: int = 0
    #: Content posts refused with a status other than 429.
    content_post_refused: int = 0
    #: Telemetry batches sent again after a 429.
    telemetry_retries: int = 0
    #: Exchanges near an end of the polled window, whose parts were sent as truncated.
    window_edge_truncated: int = 0
    #: Exchanges of a re-read window whose content the edge had already accepted (or may have),
    #: sent as telemetry without it instead of being posted again.
    content_already_accepted: int = 0
    government_skipped: int = 0


@dataclass(frozen=True, slots=True)
class CaptureScope:
    """An allowed capture-scope answer and the instant it must be asked again."""

    authorization: CaptureAuthorization
    expires_at: datetime


def scope_from_answer(
    answer: Mapping[str, Any], *, source_id: str, domain_id: str, asked_at: datetime
) -> CaptureScope | None:
    """``None`` when capture is not allowed; ``ValueError`` for a malformed answer."""
    if not isinstance(answer.get("allowed"), bool):
        raise ValueError("capture scope allowed must be a boolean")
    authorization = CaptureAuthorization.from_scope_answer(
        answer, gateway_source_id=source_id, domain_id=domain_id
    )
    if authorization is None:
        return None
    ttl = answer.get("cache_ttl_seconds")
    if not isinstance(ttl, int) or isinstance(ttl, bool) or not 1 <= ttl <= 86_400:
        raise ValueError("capture scope cache_ttl_seconds is out of range")
    return CaptureScope(authorization, asked_at + timedelta(seconds=ttl))


@cache
def _detectors() -> DetectorSet:
    default = default_detector_set()
    return DetectorSet(
        set_id="ns-gateway-poll-credentials",
        version=default.version,
        detectors=tuple(
            d for d in default.detectors if d.always_redact or d.kinds & CREDENTIAL_CATEGORIES
        ),
    )


def _drop_tail(text: str, guard: int) -> str:
    """Remove the last ``guard`` characters; a placeholder counts as one (it replaced >= 1)."""
    starts_by_end = {m.end(): m.start() for m in PLACEHOLDER_RE.finditer(text)}
    end = len(text)
    for _ in range(guard):
        if end <= 0:
            break
        end = starts_by_end.get(end, end - 1)
    return text[:end]


def _cut(text: str, limit: int) -> str:
    """At most ``limit`` characters, never ending inside a placeholder."""
    if len(text) <= limit:
        return text
    for match in PLACEHOLDER_RE.finditer(text):
        if match.start() < limit < match.end():
            return text[: match.start()]
    return text[:limit]


def _prepare(
    part: PartKind, text: str, *, source_truncated: bool, max_part_chars: int
) -> tuple[str, bool] | None:
    """``(text, truncated)`` ready to send; ``None`` when redaction failed."""
    clean = _SURROGATE.sub(_REPLACEMENT_CHAR, _CONTROL.sub(" ", text))
    result = redact(clean, part=part, config=_CREDENTIALS_ONLY, detector_set=_detectors())
    if not isinstance(result, Redacted):
        return None
    whole = _drop_tail(result.text, TRUNCATION_GUARD_CHARS) if source_truncated else result.text
    sent = _cut(whole, min(MAX_PART_CHARS, max_part_chars + TRUNCATION_GUARD_CHARS))
    return sent, source_truncated or len(sent) < len(whole)


def trace_id_for(correlation_id: str) -> str:
    """32 lowercase hex characters: the GUID itself, else the head of its sha256."""
    lowered = correlation_id.lower()
    if _GUID.fullmatch(lowered):
        trace = lowered.replace("-", "")
        if trace != _ZERO_TRACE:  # not a valid W3C trace id
            return trace
    return hashlib.sha256(correlation_id.encode("utf-8")).hexdigest()[:32]


def content_envelope(
    event: Mapping[str, Any], item: GatewayContent, authorization: CaptureAuthorization
) -> dict[str, Any] | NotSent:
    """The ``ContentEnvelope`` document for one telemetry event (its JSON ``data``).

    CPU-bound (detection); call it off the event loop. One part that cannot be redacted drops
    all content of the exchange.
    """
    candidates: tuple[tuple[PartKind, str | None, bool], ...] = (
        ("prompt", item.prompt, item.prompt_truncated),
        ("response", item.response, item.response_truncated),
    )
    parts: list[dict[str, Any]] = []
    for part, text, source_truncated in candidates:
        if part not in authorization.parts or not text:
            continue
        prepared = _prepare(
            part,
            text,
            source_truncated=source_truncated,
            max_part_chars=authorization.max_part_chars,
        )
        if prepared is None:
            return "redaction_failed"
        sent, truncated = prepared
        if sent.strip():
            parts.append({"part": part, "text": sent, "truncated": truncated})
    if not parts:
        return "empty"
    return {
        "schema_version": _ENVELOPE_SCHEMA_VERSION,
        "cloud": event["cloud"],
        "source_id": event["source_id"],
        "event_id": event["event_id"],
        # The edge compares the two when the event has one; gateway rows have none.
        "trace_id": event.get("trace_id") or trace_id_for(event["event_id"]),
        "occurred_at": event["event_time"],
        "parts": parts,
    }
