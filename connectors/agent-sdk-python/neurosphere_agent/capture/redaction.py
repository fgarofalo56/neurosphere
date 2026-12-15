"""Client-side credential redaction of one content part.

Every credential category is replaced with ``[[ns-redacted:<category>]]`` by the shared PRP-101
engine, which fails closed and normalizes the text (NFKC). Everything else, also the low-confidence
"opaque secret" guess (category ``other``), is kept on purpose: the server detects it and applies
the customer's policy.

Order matters. Detection runs on the whole bounded text BEFORE the cut to the server's limit, so
a credential that straddles the limit is found whole, and the cut never falls inside a
placeholder. When the raw text itself had to be bounded, its last ``TRUNCATION_GUARD_CHARS``
characters may hold the front half of a credential no detector recognises, so they are not sent.
The limits mirror ``neurosphere_core.interactions.capture`` (a test pins them); importing it
would load the storage SDKs into the agent process.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cache
from typing import Final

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

__all__ = ["RAW_PART_CHARS", "TRUNCATION_GUARD_CHARS", "PreparedPart", "prepare_part"]

RAW_PART_CHARS: Final = 4 * 32768
TRUNCATION_GUARD_CHARS: Final = 512

#: Controls the ``ContentEnvelope`` pattern forbids, and lone surrogates (not valid UTF-8).
_CONTROL: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SURROGATE: Final = re.compile(r"[\ud800-\udfff]")
_REPLACEMENT_CHAR: Final = chr(0xFFFD)

#: ``RedactionConfig`` redacts credential categories whatever the default mode is.
_CREDENTIALS_ONLY: Final = RedactionConfig(default_mode="keep")


@dataclass(frozen=True, slots=True)
class PreparedPart:
    """One redacted part. ``text`` stays out of ``repr``."""

    part: PartKind
    text: str = field(repr=False)
    truncated: bool
    redacted_credentials: int


@cache
def _detectors() -> DetectorSet:
    default = default_detector_set()
    return DetectorSet(
        set_id="ns-agent-credentials",
        version=default.version,
        detectors=tuple(d for d in default.detectors if d.kinds & CREDENTIAL_CATEGORIES),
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


def prepare_part(part: PartKind, text: str, max_chars: int) -> PreparedPart | None:
    """Redact, then cut. None means redaction failed and the content must be dropped."""
    raw_cut = len(text) > RAW_PART_CHARS
    bounded = _CONTROL.sub(" ", text[:RAW_PART_CHARS])
    bounded = _SURROGATE.sub(_REPLACEMENT_CHAR, bounded)
    result = redact(bounded, part=part, config=_CREDENTIALS_ONLY, detector_set=_detectors())
    if not isinstance(result, Redacted):
        return None
    whole = _drop_tail(result.text, TRUNCATION_GUARD_CHARS) if raw_cut else result.text
    sent = _cut(whole, max_chars)
    return PreparedPart(
        part=part,
        text=sent,
        truncated=raw_cut or len(sent) < len(whole),
        redacted_credentials=sum(f.count for f in result.findings if f.action == "replaced"),
    )
