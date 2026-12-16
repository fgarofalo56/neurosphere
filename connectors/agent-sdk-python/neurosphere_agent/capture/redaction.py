"""Client-side credential redaction of one content part.

Every credential category, and every long opaque run that looks like key material (category
``other``), is replaced with ``[[ns-redacted:<category>]]`` by the shared PRP-101 engine, which
fails closed and normalizes the text (NFKC). Everything else, such as an email address or a card
number, is kept on purpose: the server detects it and applies the customer's policy.

The labelled patterns of the engine (``password=``, ``api-key:``) read at most
``_LABELLED_VALUE_CHARS`` characters of a value. ``_WholeValue`` extends them here to the whole
unbroken value: what is left over after the label is gone could not be recognised later.

Order matters. Detection runs on the whole bounded text BEFORE the size cut, so a credential that
straddles the cut is found whole, and the cut never falls inside a placeholder. When the raw text
itself had to be bounded, its last ``TRUNCATION_GUARD_CHARS`` characters may hold the front half
of a credential no detector recognises, so they are not sent.

The edge drops that same number of characters from the end of every part flagged ``truncated``,
then stores at most the policy's limit. A part cut here for size is therefore sent with that many
characters more than the limit, and a part that fits in this room is sent whole and not flagged.

The limits mirror ``neurosphere_core.interactions.capture`` (a test pins them); importing it
would load the storage SDKs into the agent process.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from functools import cache
from typing import Final

from neurosphere_core.classification import (
    CREDENTIAL_CATEGORIES,
    PLACEHOLDER_RE,
    Detector,
    DetectorSet,
    Match,
    PartKind,
    Redacted,
    RedactionConfig,
    default_detector_set,
    redact,
)

from neurosphere_agent.capture.scope import MAX_PART_CHARS

__all__ = ["RAW_PART_CHARS", "TRUNCATION_GUARD_CHARS", "PreparedPart", "prepare_part"]

RAW_PART_CHARS: Final = 4 * 32768
TRUNCATION_GUARD_CHARS: Final = 512

#: Controls the ``ContentEnvelope`` pattern forbids, and lone surrogates (not valid UTF-8).
_CONTROL: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SURROGATE: Final = re.compile(r"[\ud800-\udfff]")
_REPLACEMENT_CHAR: Final = chr(0xFFFD)

#: The engine redacts credential categories and ``always_redact`` detectors whatever the mode is.
_CREDENTIALS_ONLY: Final = RedactionConfig(default_mode="keep")

#: Most value characters the engine's labelled patterns match.
_LABELLED_VALUE_CHARS: Final = 512
#: Detectors with such patterns.
_LABELLED_KINDS: Final = frozenset({"password_assignment", "vendor_api_key"})
_QUOTES: Final = "\"'"
_VALUE_RUN: Final = re.compile(r"[^\s\"']*")
#: The start of a quoted value too long for a labelled pattern, with its (escaped) quote.
_LONG_QUOTED: Final = re.compile(r"(?P<quote>(?<!\\)\\{0,8}[\"'])(?P<run>[^\s\"']{512,}+)")
#: Text before a long quoted value that is searched for its label, and how much of the value.
_LABEL_WINDOW: Final = 512
_VALUE_HEAD: Final = 64


@dataclass(frozen=True, slots=True)
class PreparedPart:
    """One redacted part. ``text`` stays out of ``repr``.

    ``truncated`` is the wire flag: text is missing at the end. ``over_limit`` says that the edge
    will store less than ``text``, because the policy's limit is lower.
    """

    part: PartKind
    text: str = field(repr=False)
    truncated: bool
    redacted_credentials: int
    over_limit: bool = False


class _WholeValue:
    """A labelled-value detector whose matches cover the whole unbroken value.

    Two cases go past the inner patterns. An unquoted value is matched up to the maximum width:
    the match is extended to the next blank or quote. A quoted value needs its closing quote
    within the maximum width, so a longer one is not matched at all: the inner detector judges
    the label with the head of the value instead, and the match is extended the same way.
    """

    def __init__(self, inner: Detector) -> None:
        self._inner = inner
        self.detector_id: str = inner.detector_id
        self.version: str = inner.version
        self.kinds: frozenset[str] = inner.kinds
        self.always_redact: bool = inner.always_redact

    def find(self, text: str) -> tuple[Match, ...]:
        found = [self._extended(text, m) for m in self._inner.find(text)]
        for long_value in _LONG_QUOTED.finditer(text):
            found.extend(self._quoted(text, long_value))
        return tuple(found)

    @staticmethod
    def _extended(text: str, match: Match) -> Match:
        # A match that ends with its closing quote is complete.
        if match.end - match.start < _LABELLED_VALUE_CHARS or text[match.end - 1] in _QUOTES:
            return match
        run = _VALUE_RUN.match(text, match.end)
        return match if run is None else replace(match, end=run.end())

    def _quoted(self, text: str, long_value: re.Match[str]) -> list[Match]:
        start, end = long_value.span("run")
        offset = max(0, start - _LABEL_WINDOW)
        # A backslash at the end of the head would escape the closing quote.
        head = text[offset : start + _VALUE_HEAD].rstrip("\\")
        closed = end < len(text) and text[end] in _QUOTES
        out: list[Match] = []
        for match in self._inner.find(head + long_value["quote"]):
            first = match.start + offset
            if first <= start < match.end + offset:
                # A span that includes the opening quote includes the closing one.
                stop = end + 1 if closed and first < start else end
                out.append(replace(match, start=first, end=stop))
        return out


@cache
def _detectors() -> DetectorSet:
    default = default_detector_set()
    return DetectorSet(
        set_id="ns-agent-credentials",
        version=default.version,
        detectors=tuple(
            _WholeValue(d) if d.kinds & _LABELLED_KINDS else d
            for d in default.detectors
            if d.always_redact or d.kinds & CREDENTIAL_CATEGORIES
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


def prepare_part(part: PartKind, text: str, max_chars: int) -> PreparedPart | None:
    """Redact, then cut. None means redaction failed and the content must be dropped.

    ``max_chars`` is what the policy lets the edge store. The result can be longer by up to
    ``TRUNCATION_GUARD_CHARS`` (never above the envelope's own limit); the edge removes the rest.
    """
    raw_cut = len(text) > RAW_PART_CHARS
    bounded = _CONTROL.sub(" ", text[:RAW_PART_CHARS])
    bounded = _SURROGATE.sub(_REPLACEMENT_CHAR, bounded)
    result = redact(bounded, part=part, config=_CREDENTIALS_ONLY, detector_set=_detectors())
    if not isinstance(result, Redacted):
        return None
    whole = _drop_tail(result.text, TRUNCATION_GUARD_CHARS) if raw_cut else result.text
    sent = _cut(whole, min(MAX_PART_CHARS, max_chars + TRUNCATION_GUARD_CHARS))
    return PreparedPart(
        part=part,
        text=sent,
        truncated=raw_cut or len(sent) < len(whole),
        redacted_credentials=sum(f.count for f in result.findings if f.action == "replaced"),
        over_limit=len(sent) > max_chars,
    )
