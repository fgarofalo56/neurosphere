"""Content the edge locates itself: OTLP tool attributes and the pushed ``ContentEnvelope``
(PRP-111 item 2).

Tool attribute names are the OpenTelemetry GenAI names recorded in item 1. They are NOT body
fields and never belong in ``payload/guard.py``: extraction reads them from the parsed span
before mapping, and the mapping carries no tool content onto the event.

Everything handled here is secret-grade. :class:`ContentError` carries a reason code only and is
always raised outside an ``except`` block: a pydantic ``ValidationError`` holds input values, so
it must not survive as a cause or context either.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any, Final

from neurosphere_contracts.telemetry.v1.content_envelope import ContentEnvelope
from neurosphere_contracts.telemetry.v1.telemetry_event import TelemetryEvent
from neurosphere_core.interactions import (
    TRUNCATION_GUARD_CHARS,
    ExtractedBody,
    ExtractedPart,
    PartName,
    decode_any_value,
    extracted_part,
)

from neurosphere_api.ingest import otlp_mapping as om
from neurosphere_api.ingest.reasons import ContentDropReason

__all__ = [
    "TOOL_INPUT_ATTRIBUTES",
    "TOOL_OUTPUT_ATTRIBUTES",
    "ContentError",
    "content_body",
    "extract_tool_parts",
    "has_tool_attributes",
    "without_tool_attributes",
]

TOOL_INPUT_ATTRIBUTES: Final = ("gen_ai.tool.call.arguments",)
TOOL_OUTPUT_ATTRIBUTES: Final = ("gen_ai.tool.call.result",)
_TOOL_PARTS: Final[tuple[tuple[PartName, tuple[str, ...]], ...]] = (
    ("tool_input", TOOL_INPUT_ATTRIBUTES),
    ("tool_output", TOOL_OUTPUT_ATTRIBUTES),
)
_TOOL_ATTRIBUTES: Final = frozenset(TOOL_INPUT_ATTRIBUTES + TOOL_OUTPUT_ATTRIBUTES)


class ContentError(ValueError):
    """Pushed content that is not captured. ``str()`` is the reason code only."""

    def __init__(self, reason: ContentDropReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


# -- OTLP tool attributes ------------------------------------------------------------------------


def _attributes(span: Any) -> list[Any]:
    attributes = span.get("attributes") if isinstance(span, dict) else None
    return attributes if isinstance(attributes, list) else []


def _is_tool_attribute(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    key = item.get("key")
    return isinstance(key, str) and key in _TOOL_ATTRIBUTES


def has_tool_attributes(span: Any) -> bool:
    """True when the span itself carries a tool content attribute (names only, no decoding)."""
    return any(_is_tool_attribute(item) for item in _attributes(span))


def without_tool_attributes(span: Any) -> Any:
    """A copy of the span without its own tool content attributes (the span itself when it has
    none), so that a search for body fields never enters tool content."""
    if not has_tool_attributes(span):
        return span
    return {**span, "attributes": [a for a in span["attributes"] if not _is_tool_attribute(a)]}


def extract_tool_parts(span: Any) -> list[ExtractedPart]:
    """The ``tool_input`` and ``tool_output`` parts of one raw OTLP span, in that order.

    Reads only the span's own top-level ``attributes`` (not its events, links or resource) and
    only exact names.
    """
    values: dict[str, list[Any]] = {}
    for item in _attributes(span):
        if _is_tool_attribute(item):
            values.setdefault(item["key"], []).append(decode_any_value(item.get("value")))
    parts: list[ExtractedPart] = []
    for kind, names in _TOOL_PARTS:
        part = extracted_part(kind, [value for name in names for value in values.get(name, ())])
        if part is not None:
            parts.append(part)
    return parts


# -- pushed content ------------------------------------------------------------------------------


def _validated(content: Any, scope: om.Scope) -> ContentEnvelope | None:
    """The envelope, or ``None`` when malformed. The producer may leave out what it does not
    know (cloud, source); those are filled from the resolved scope before validation."""
    if not isinstance(content, Mapping):
        return None
    try:
        return ContentEnvelope.model_validate(
            {"cloud": scope.cloud, "source_id": scope.source_id, **content}
        )
    except Exception:
        # The exception holds the content, so it is dropped here, whatever it is.
        return None


def _leaves_something(part: ExtractedPart) -> bool:
    """False when the pipeline could store nothing of ``part``: it is blank, or it was cut and
    only the tail that is never stored (``TRUNCATION_GUARD_CHARS``) has any text."""
    kept = part.text[:-TRUNCATION_GUARD_CHARS] if part.truncated else part.text
    return bool(kept.strip())


def content_body(
    content: Any, *, scope: om.Scope, event: TelemetryEvent
) -> tuple[ExtractedBody, str | None]:
    """The pipeline input for content pushed with ``event``, and the envelope's span id.

    Raises :class:`ContentError` unless ``content`` is a valid ``ContentEnvelope`` for exactly
    this event in this scope, with something to keep. A trace id is compared only when the event
    has one. Parts that would leave nothing are left out.
    """
    envelope = _validated(content, scope)
    if envelope is None:
        raise ContentError(ContentDropReason.ENVELOPE_INVALID)
    if envelope.cloud != scope.cloud:
        raise ContentError(ContentDropReason.CLOUD_MISMATCH)
    if envelope.source_id.root != scope.source_id:
        raise ContentError(ContentDropReason.SOURCE_ID_MISMATCH)
    if envelope.event_id.root != event.event_id.root:
        raise ContentError(ContentDropReason.EVENT_ID_MISMATCH)
    if event.trace_id is not None and envelope.trace_id.root != event.trace_id.root:
        raise ContentError(ContentDropReason.TRACE_ID_MISMATCH)
    kinds = [item.part.root for item in envelope.parts]
    if len(set(kinds)) != len(kinds):
        # A contract rule the generated model does not express.
        raise ContentError(ContentDropReason.DUPLICATE_PART)
    body = ExtractedBody.from_envelope(envelope)
    parts = tuple(part for part in body.parts if _leaves_something(part))
    if not parts:
        raise ContentError(ContentDropReason.BLANK_CONTENT)
    span_id = envelope.span_id.root if envelope.span_id is not None else None
    return replace(body, parts=parts), span_id
