"""``capture_interaction``: one explicit, opt-in content send per interaction.

Order in one call: opted in and initialised, the server's scope answer, the part intersection,
credential redaction, the cut to the server's limit, one post. The content post is made at most
once (it is repeated only on 429, which the edge answers before processing anything): interaction
ids are random at the edge, so a blind retry could store the same content twice.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import uuid
from datetime import UTC, datetime
from typing import Any, Final

from neurosphere_connector_otel_generic.convert import telemetry_event_to_cloudevent
from neurosphere_core.classification import PartKind
from opentelemetry import trace

from neurosphere_agent._client import EdgeClient, interactions_path
from neurosphere_agent._state import current_runtime
from neurosphere_agent.capture.counters import (
    FAILED,
    REDACTED_CREDENTIALS,
    SENT,
    SKIPPED_NO_POLICY,
    count,
)
from neurosphere_agent.capture.options import ALL_PARTS, CaptureOptions, resolve
from neurosphere_agent.capture.outcome import CaptureOutcome, CaptureReason
from neurosphere_agent.capture.redaction import PreparedPart, prepare_part
from neurosphere_agent.capture.scope import ScopeCache

__all__ = ["capture_interaction"]

_log = logging.getLogger("neurosphere_agent")

_EVENT_SCHEMA_VERSION: Final = "1.0.0"
_ENVELOPE_SCHEMA_VERSION: Final = "1.2.0"
_EVENT_ID_SUFFIX: Final = ":interaction"
_MAX_ID_CHARS: Final = 256
_SPAN_EVENT_ID: Final = re.compile(r"([0-9a-f]{32}):([0-9a-f]{16})")
_CANONICAL_DOMAIN: Final = re.compile(r"(commercial|government):[^:]+:[^:]+:domain:.+")

_EDGE_FAILURES: Final = {
    "dropped": CaptureReason.EDGE_DROPPED,
    "shed": CaptureReason.EDGE_SHED,
    "failed": CaptureReason.EDGE_FAILED,
}

_scopes_lock = threading.Lock()
_scopes: ScopeCache | None = None


def _scopes_for(client: EdgeClient) -> ScopeCache:
    """The cache of this client; a new ``init`` (other edge or credential) starts an empty one."""
    global _scopes
    with _scopes_lock:
        if _scopes is None or _scopes.client is not client:
            _scopes = ScopeCache(client)
        return _scopes


def capture_interaction(
    event_id: str,
    *,
    prompt: str | None = None,
    response: str | None = None,
    tool_input: str | None = None,
    tool_output: str | None = None,
    system_instructions: str | None = None,
) -> CaptureOutcome:
    """Send the given parts of one interaction, if the application and the server both allow it.

    ``event_id`` is the id of the span or event the content belongs to; a span's id is
    ``<trace id>:<span id>`` in lowercase hex. The call blocks until the edge answers. It never
    raises for a failure: read ``outcome.reason`` and ``capture_counters()``.
    """
    given: dict[PartKind, Any] = {
        "prompt": prompt,
        "response": response,
        "tool_input": tool_input,
        "tool_output": tool_output,
        "system_instructions": system_instructions,
    }
    try:
        return _capture(event_id, given)
    except Exception:
        # Deliberately without the exception: its text could quote content.
        return _failed(CaptureReason.INTERNAL_ERROR)


def _failed(reason: str, **details: Any) -> CaptureOutcome:
    count(FAILED)
    _log.warning("interaction capture failed", extra={"code": reason})
    return CaptureOutcome(False, reason, **details)


def _skipped(reason: str, **details: Any) -> CaptureOutcome:
    count(SKIPPED_NO_POLICY)
    return CaptureOutcome(False, reason, **details)


def _capture(event_id: str, given: dict[PartKind, Any]) -> CaptureOutcome:
    options = resolve()
    if not options.enabled:
        return CaptureOutcome(False, CaptureReason.DISABLED)
    runtime = current_runtime()
    if runtime is None:
        return CaptureOutcome(False, CaptureReason.NOT_CONFIGURED)
    domain_id = options.domain_id
    if domain_id is None:
        return _failed(CaptureReason.DOMAIN_NOT_SET)
    if not isinstance(event_id, str) or not event_id:
        return _failed(CaptureReason.INVALID_INPUT)

    scopes = _scopes_for(runtime.client)
    scope = scopes.get(options.source_id, domain_id)
    if scope.failure is not None:
        return _failed(scope.failure)
    if not scope.allowed:
        return _skipped(CaptureReason.NO_POLICY)

    permitted = scope.parts.intersection(options.parts)
    prepared: list[PreparedPart] = []
    for name in ALL_PARTS:
        text = given[name]
        if name not in permitted or text is None:
            continue
        if not isinstance(text, str):
            return _failed(CaptureReason.INVALID_INPUT)
        part = prepare_part(name, text, scope.max_part_chars)
        if part is None:
            return _failed(CaptureReason.REDACTION_FAILED)
        if part.redacted_credentials:
            count(REDACTED_CREDENTIALS, part.redacted_credentials)
        if part.text.strip():
            prepared.append(part)
    if not prepared:
        return _skipped(CaptureReason.NOTHING_TO_SEND)

    document = _document(event_id, domain_id, options, runtime.agent_id, prepared)
    # Not ASCII-escaped: five full parts must stay under the edge's 1 MiB body cap.
    body = json.dumps(document, ensure_ascii=False).encode("utf-8")
    outcome, answer = runtime.client.post_json(interactions_path(), body)
    details: dict[str, Any] = {
        "parts": tuple(p.part for p in prepared),
        "truncated_parts": tuple(p.part for p in prepared if p.truncated),
        "redacted_credentials": sum(p.redacted_credentials for p in prepared),
        "status": outcome.status,
    }
    if not outcome.ok:
        return _failed(outcome.reason, **details)
    result = answer.get("capture") if answer is not None else None
    if result == "captured":
        count(SENT)
        return CaptureOutcome(True, CaptureReason.CAPTURED, **details)
    if result == "skipped_no_policy":
        scopes.forget(options.source_id, domain_id)  # the policy changed under the cached answer
        return _skipped(CaptureReason.NO_POLICY, **details)
    reason = _EDGE_FAILURES.get(result) if isinstance(result, str) else None
    return _failed(reason or CaptureReason.RESULT_UNKNOWN, **details)


def _interaction_event_id(event_id: str) -> str:
    """The interaction's own id, so deduplication never discards it for the original event."""
    room = _MAX_ID_CHARS - len(_EVENT_ID_SUFFIX)
    if len(event_id) > room:
        digest = hashlib.sha256(event_id.encode("utf-8")).hexdigest()
        event_id = f"{event_id[: room - len(digest) - 1]}-{digest}"
    return event_id + _EVENT_ID_SUFFIX


def _trace_ids(event_id: str) -> tuple[str, str | None]:
    """Trace and span id: from a span event id, else the current span, else a new trace id."""
    match = _SPAN_EVENT_ID.fullmatch(event_id)
    if match is not None and int(match[1], 16) and int(match[2], 16):
        return match[1], match[2]
    context = trace.get_current_span().get_span_context()
    if context.is_valid:
        return format(context.trace_id, "032x"), format(context.span_id, "016x")
    return uuid.uuid4().hex, None


def _document(
    event_id: str,
    domain_id: str,
    options: CaptureOptions,
    agent_id: str | None,
    parts: list[PreparedPart],
) -> dict[str, Any]:
    """``{"event", "content"}``. What the SDK does not know (customer, and the source or cloud
    when not configured) is left out for the edge to fill from the producer registration."""
    interaction_id = _interaction_event_id(event_id)
    trace_id, span_id = _trace_ids(event_id)
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    # No span id, kind or tokens: the event must not look like a second copy of the span.
    event: dict[str, Any] = {
        "schema_version": _EVENT_SCHEMA_VERSION,
        "event_id": interaction_id,
        "event_time": at,
        "domain_id": domain_id,
        "trace_id": trace_id,
        "span_kind": "unknown",
    }
    content: dict[str, Any] = {
        "schema_version": _ENVELOPE_SCHEMA_VERSION,
        "event_id": interaction_id,
        "trace_id": trace_id,
        "occurred_at": at,
        "parts": [{"part": p.part, "text": p.text, "truncated": p.truncated} for p in parts],
    }
    if span_id is not None:
        content["span_id"] = span_id
    if agent_id and len(agent_id) <= _MAX_ID_CHARS:
        event["external_agent_id"] = agent_id
    if options.source_id is not None:
        event["source_id"] = content["source_id"] = options.source_id
    domain = _CANONICAL_DOMAIN.fullmatch(domain_id)
    if domain is not None:
        event["cloud"] = content["cloud"] = domain[1]
    source = f"urn:neurosphere:agent:{agent_id or 'unknown'}"
    return {"event": telemetry_event_to_cloudevent(event, source=source), "content": content}
