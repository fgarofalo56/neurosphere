"""Reassembles API Management LLM message chunks into transient per-request text (PRP-111).

One exchange (``CorrelationId``) can span many rows: the gateway splits a long message into 32 KB
chunks numbered by ``SequenceNumber``. Whether a chunk is a fragment of one JSON text or JSON of
its own is not documented, so chunks are joined as opaque text and never parsed.

The values here hold raw, unredacted content. They exist only between the query and the caller's
redaction, so text is kept out of every ``repr``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from neurosphere_connector_azure_monitor.queries import MAX_ROWS, CaptureAuthorization

__all__ = ["MAX_MESSAGE_CHARS", "GatewayContent", "GatewayContentResult", "assemble_content"]

#: Characters kept per message. The documented maximum is 2 MB, but the edge reads at most 131,072
#: raw characters of a part (core ``RAW_PART_CHARS``, four times the largest stored part), so
#: anything beyond that would be held in memory only to be dropped later.
MAX_MESSAGE_CHARS: Final = 131_072

_EMPTY_TEXT: Final = frozenset({"", "[]", "{}"})
_SURROGATE: Final = re.compile(r"[\ud800-\udfff]")


@dataclass(frozen=True)
class GatewayContent:
    """Raw message text of one gateway request; a part that was not read or was empty is None."""

    correlation_id: str
    prompt: str | None = field(default=None, repr=False)
    response: str | None = field(default=None, repr=False)
    prompt_truncated: bool = False
    response_truncated: bool = False


@dataclass(frozen=True)
class GatewayContentResult:
    """``partial``: some content may be missing; ``omitted_correlations`` counts ids left out."""

    items: tuple[GatewayContent, ...]
    partial: bool = False
    omitted_correlations: int = 0


def _chunk_text(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return None if value in _EMPTY_TEXT else value


def _join(rows: Iterable[Mapping[str, Any]], column: str) -> tuple[str | None, bool]:
    kept: list[str] = []
    room = MAX_MESSAGE_CHARS
    truncated = False
    for row in rows:
        chunk = _chunk_text(row.get(column))
        if chunk is None:
            continue
        if len(chunk) > room:
            kept.append(chunk[:room])
            truncated = True
            break
        kept.append(chunk)
        room -= len(chunk)
    if not kept:
        return None, False
    text = "".join(kept)
    if _SURROGATE.search(text):
        # A chunk boundary can split a surrogate pair. Rejoin pairs and replace strays: text that
        # cannot be encoded would fail later in an error object that holds the whole text.
        text = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    return text, truncated


def _sequence_key(row: Mapping[str, Any]) -> tuple[bool, int]:
    number = row.get("SequenceNumber")
    return (False, number) if isinstance(number, int) else (True, 0)


def assemble_content(
    rows: Sequence[Mapping[str, Any]], authorization: CaptureAuthorization, *, has_error: bool
) -> GatewayContentResult:
    """Group ``rows`` by correlation id; only the authorised parts are ever looked at.

    An exchange that may be missing chunks is left out and counted. At the row cap that is the
    last one (the query orders by correlation id). When the API reported an error the gap can be
    anywhere, and a missing chunk cannot be detected, so every exchange is left out.
    """
    groups: dict[str, list[Mapping[str, Any]]] = {}
    last: str | None = None
    for row in rows:
        correlation_id = row.get("CorrelationId")
        if isinstance(correlation_id, str) and correlation_id:  # without one it joins no event
            groups.setdefault(correlation_id, []).append(row)
            last = correlation_id
    if has_error:
        return GatewayContentResult(items=(), partial=True, omitted_correlations=len(groups))
    capped = len(rows) >= MAX_ROWS
    omitted = 0
    if capped and last is not None:
        del groups[last]
        omitted = 1

    items: list[GatewayContent] = []
    for correlation_id, chunks in groups.items():
        ordered = sorted(chunks, key=_sequence_key)
        prompt = response = None
        prompt_truncated = response_truncated = False
        if "prompt" in authorization.parts:
            prompt, prompt_truncated = _join(ordered, "RequestMessages")
        if "response" in authorization.parts:
            response, response_truncated = _join(ordered, "ResponseMessages")
        if prompt is None and response is None:
            continue
        items.append(
            GatewayContent(
                correlation_id=correlation_id,
                prompt=prompt,
                response=response,
                prompt_truncated=prompt_truncated,
                response_truncated=response_truncated,
            )
        )
    return GatewayContentResult(items=tuple(items), partial=capped, omitted_correlations=omitted)
