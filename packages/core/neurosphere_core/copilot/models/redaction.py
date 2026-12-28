"""Outbound redaction: nothing PII- or secret-shaped leaves the boundary in a prompt.

The orchestrator pseudonymizes people before it builds a request; this is the adapter-side
backstop, applied to every string the adapter would serialize (system text, turns, tool-call
arguments, tool descriptions). It is deliberately conservative: GUIDs (directory object ids)
are replaced too. Replacement markers are fixed words, never derived from the matched value.

Masked: tokens, keys, credential phrasing (``password is X``, ``pwd=X``, ``pin is 1234``,
generic ``*token*/*secret*/*password*/*api_key* = value``; the label is kept, the value masked),
emails, GUIDs, SSNs, phone numbers (US formats and E.164), street addresses (house number,
street name, bounded suffix list) and card-like digit runs.

The patterns live in ``neurosphere_core.classification.text_rules`` (issue 408). The broad rules
run first and set the markers above; the measured PRP-101 credential detectors then read what is
left, so a format only they know (a URL with userinfo, a connection string, a GitHub token) is
masked too. Low-confidence detector matches are not used.

Two shapes are kept from the long-opaque-run rule only, because masking them breaks citations
(issue 483): an aggregate point id (``agg-`` and 40 hex digits), and, in a tool result, the
address of a page under the deployment's docs address. See
:func:`~neurosphere_core.classification.text_rules.mask_opaque_runs` for the exact shapes.

Wire identifiers: ``tool_call_id`` / ``call_id`` must be opaque tokens
(``[A-Za-z0-9_.:-]{1,128}``); anything else is replaced by a deterministic hash-derived id (the
same input always maps to the same id, so call/result pairing survives) rather than failing the
turn. ``tool_name`` is never redacted (that would break function calling); it is validated
against the registered tool-name pattern and a mismatch raises ``ValueError``.

Known limit: person names are NOT detected (there is no NER here). People are pseudonymized by
the orchestrator before the request is built; this module cannot catch a free-text name.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from typing import Any, Final

from neurosphere_core.classification import text_rules
from neurosphere_core.copilot.models.types import (
    ConversationTurn,
    ModelRequest,
    ToolCallRequest,
    ToolSpec,
)

#: The marker for each credential category a shared detector reports.
_CREDENTIAL_MARKERS: Final[Mapping[str, str]] = {
    "private_key": "[private-key]",
    "jwt": "[token]",
    "bearer_token": "[token]",
}
#: Personal data, after the credential rules. Phones run before the card rule.
_PERSONAL_RULES: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    (text_rules.GUID, "[id]"),
    (text_rules.SSN_SHAPE, "[ssn]"),
    (text_rules.PHONE_E164, "[phone]"),
    (text_rules.PHONE_US, "[phone]"),
    (text_rules.CARD_RUN, "[card]"),
    (text_rules.STREET_ADDRESS, "[address]"),
)


_SAFE_CALL_ID: Final = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_TOOL_NAME: Final = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{0,63}$")


def safe_call_id(call_id: str) -> str:
    """The id itself when opaque-token shaped, else a deterministic hash-derived id."""
    if _SAFE_CALL_ID.fullmatch(call_id):
        return call_id
    return "call_" + hashlib.sha256(call_id.encode("utf-8")).hexdigest()[:32]


def _checked_tool_name(name: str) -> str:
    if not _TOOL_NAME.fullmatch(name):
        raise ValueError("tool_name does not match the registered tool-name pattern")
    return name


def redact_text(text: str, *, docs_base_url: str | None = None) -> str:
    """Replace PII- and secret-shaped substrings with fixed markers.

    ``docs_base_url`` is the deployment's docs address. Pass it only for a tool result.
    """
    text = text_rules.PRIVATE_KEY_BLOCK.sub("[private-key]", text)
    text = text_rules.replace_spans(text, text_rules.jwt_spans(text), "[token]")
    text = text_rules.BEARER_TOKEN.sub("[token]", text)
    # Credential phrasing keeps the label and masks the value.
    text = text_rules.CREDENTIAL_LABEL.sub(r"\1\2[credential]", text)
    text = text_rules.PASSCODE_VALUE.sub(r"\1\2[credential]", text)
    text = text_rules.mask_named_secrets(text, "[credential]")
    text = text_rules.PREFIXED_KEY.sub("[credential]", text)
    text = text_rules.ACCESS_KEY_ID.sub("[credential]", text)
    text = text_rules.replace_spans(text, text_rules.email_spans(text), "[email]")
    for pattern, marker in _PERSONAL_RULES:
        text = pattern.sub(marker, text)
    text = text_rules.mask_opaque_runs(text, "[credential]", docs_base_url=docs_base_url)
    return _mask_detected(text)


def _mask_detected(text: str) -> str:
    out: list[str] = []
    cursor = 0
    for start, end, category in text_rules.credential_spans(text):
        out.append(text[cursor:start])
        out.append(_CREDENTIAL_MARKERS.get(category, "[credential]"))
        cursor = end
    out.append(text[cursor:])
    return "".join(out)


def redact_value(value: Any) -> Any:
    """Redact every string leaf of a JSON-like value (dict keys are structure, kept)."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: redact_value(v) for k, v in value.items()}  # pyright: ignore[reportUnknownVariableType]
    if isinstance(value, list | tuple):
        return [redact_value(v) for v in value]  # pyright: ignore[reportUnknownVariableType]
    return value


def _redact_turn(turn: ConversationTurn, docs_base_url: str | None) -> ConversationTurn:
    return turn.model_copy(
        update={
            "content": redact_text(
                turn.content, docs_base_url=docs_base_url if turn.role == "tool" else None
            ),
            "tool_call_id": None if turn.tool_call_id is None else safe_call_id(turn.tool_call_id),
            "tool_calls": tuple(
                ToolCallRequest(
                    call_id=safe_call_id(c.call_id),
                    tool_name=_checked_tool_name(c.tool_name),
                    arguments=redact_value(c.arguments),
                )
                for c in turn.tool_calls
            ),
        }
    )


def redact_request(request: ModelRequest) -> ModelRequest:
    """A copy of ``request`` that is safe to serialize onto the wire."""
    return request.model_copy(
        update={
            "system": redact_text(request.system),
            "turns": tuple(_redact_turn(t, request.docs_base_url) for t in request.turns),
            "tools": tuple(
                ToolSpec(
                    name=t.name,
                    description=redact_text(t.description),
                    parameters=redact_value(t.parameters),
                )
                for t in request.tools
            ),
        }
    )
