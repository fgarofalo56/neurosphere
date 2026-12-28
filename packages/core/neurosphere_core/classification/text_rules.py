"""Value rules shared by the copilot, log, audit and SIEM redactors (issue 408).

Those redactors each carried their own patterns. They live here now, once, beside the measured
detectors, and every one of them runs in linear time. The callers keep what is theirs: which
rules run, in which order, the marker text, and every rule about field NAMES.

Two kinds of rule:

- :func:`credential_spans` runs the PRP-101 credential detectors. It is the preferred rule.
- The broader rules (``mask_*``, ``*_spans`` and the patterns below) match more than the
  detectors do, on purpose: a card run without a Luhn check, a bearer token of any length, an SSN
  with an excluded area number, any opaque run of 40 characters. The detectors are narrower
  because capture policies report what they find; these callers only replace. Dropping a broad
  rule would let text through that is redacted today, so they stay.

Pure: no I/O, no logging, and nothing here raises with input text.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from functools import cache
from typing import Final

from neurosphere_core.classification.detectors.secret_detectors import (
    JwtDetector,
    secret_detectors,
)
from neurosphere_core.classification.models import CREDENTIAL_CATEGORIES
from neurosphere_core.classification.protocol import Detector

__all__ = [
    "ACCESS_KEY_ID",
    "ANY_GUID",
    "BEARER_ANY",
    "BEARER_TOKEN",
    "CARD_RUN",
    "CREDENTIAL_LABEL",
    "GUID",
    "KEY_ASSIGNMENT",
    "PASSCODE_VALUE",
    "PHONE_E164",
    "PHONE_US",
    "PREFIXED_KEY",
    "PRIVATE_KEY_BLOCK",
    "PRIVATE_KEY_HEADER",
    "SSN_SHAPE",
    "STREET_ADDRESS",
    "credential_spans",
    "docs_url_spans",
    "email_spans",
    "jwt_spans",
    "mask_named_secrets",
    "mask_opaque_runs",
    "replace_spans",
]

Span = tuple[int, int]

# --- broad patterns (each measured linear in tests/security/redaction_rule_sets) ---------------

PRIVATE_KEY_BLOCK: Final = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"
)
PRIVATE_KEY_HEADER: Final = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
BEARER_TOKEN: Final = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
BEARER_ANY: Final = re.compile(r"(?i)\bbearer\s+\S")
_VALUE: Final = r"(\"[^\"]*\"|'[^']*'|\S+)"
#: Credential phrasing: groups 1 and 2 are the label and its separator, group 3 the value.
CREDENTIAL_LABEL: Final = re.compile(
    r"(?i)\b(account[-_]?key|shared[-_]?access[-_]?key|sharedaccesssignature|sig"
    r"|password|passwd|pwd|passcode|pin|api[-_ ]?key|client[-_ ]?secret|secret)"
    r"([\"']?(?:\s*[=:]\s*|\s+is\s+))(?![\[\s])" + _VALUE
)
PASSCODE_VALUE: Final = re.compile(r"(?i)\b(passcode)(\s+)(?![\[\s]|is\b)(\S+)")
#: A connection-string assignment whatever its value (the audit guard refuses the label itself).
KEY_ASSIGNMENT: Final = re.compile(r"(?i)\b(accountkey|sharedaccesskey|password|pwd|sig)=")
PREFIXED_KEY: Final = re.compile(r"\b(?:sk|pk|ghp|gho|xox[bap])[-_][A-Za-z0-9_-]{16,}\b")
ACCESS_KEY_ID: Final = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_GUID_BODY: Final = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
GUID: Final = re.compile(rf"(?i)\b{_GUID_BODY}\b")
#: A GUID also inside a longer run (the audit and SIEM rule).
ANY_GUID: Final = re.compile(rf"(?i){_GUID_BODY}")
SSN_SHAPE: Final = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
#: E.164 needs a leading "+", US formats need separators, so dates (2025-04-14), versions
#: (1.1.0), SSNs (3-2-4) and plain counts never match.
PHONE_E164: Final = re.compile(r"(?<![\w+])\+\d{8,15}\b")
PHONE_US: Final = re.compile(
    r"(?<![\w.-])(?:\+1[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}\b"
)
CARD_RUN: Final = re.compile(r"\b(?:\d[ -]?){13,19}\b")
STREET_ADDRESS: Final = re.compile(
    r"(?i)\b\d{1,6}\s+(?:(?:[a-z][a-z'.-]*|\d+(?:st|nd|rd|th))\s+){1,4}?"
    r"(?:st|street|ave|avenue|rd|road|blvd|boulevard|ln|lane|dr|drive|ct|court|way"
    r"|pl|place|pkwy|hwy)\b\.?"
)

# --- spans -------------------------------------------------------------------------------------

_JWT: Final = JwtDetector()
#: The ``@`` and domain of an address. The local part is found by walking left from the ``@``,
#: so text without an ``@`` costs one scan (a pattern that starts with the local part retries
#: every suffix of a long run).
_AT_DOMAIN: Final = re.compile(r"@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_LOCAL_CHARS: Final = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._%+-"
)


def replace_spans(text: str, spans: Iterable[Span], replacement: str | Callable[[str], str]) -> str:
    """``text`` with each span replaced. Spans are in order; an overlapping one is merged."""
    out: list[str] = []
    cursor = 0
    pending: Span | None = None

    def flush(span: Span) -> None:
        matched = text[span[0] : span[1]]
        out.append(text[cursor : span[0]])
        out.append(replacement if isinstance(replacement, str) else replacement(matched))

    for start, end in spans:
        if pending is not None and start < pending[1]:
            pending = (pending[0], max(pending[1], end))
            continue
        if pending is not None:
            flush(pending)
            cursor = pending[1]
        pending = (start, end)
    if pending is not None:
        flush(pending)
        cursor = pending[1]
    out.append(text[cursor:])
    return "".join(out)


def jwt_spans(text: str) -> list[Span]:
    """``eyJ`` header, payload and optional signature, also glued to a preceding word."""
    return [(m.start, m.end) for m in _JWT.find(text)]


def email_spans(text: str) -> list[Span]:
    """Addresses, leftmost first and not overlapping."""
    spans: list[Span] = []
    floor = 0
    for found in _AT_DOMAIN.finditer(text):
        start = found.start()
        while start > floor and text[start - 1] in _LOCAL_CHARS:
            start -= 1
        if start < found.start():
            spans.append((start, found.end()))
            floor = found.end()
    return spans


@cache
def _credential_detectors() -> tuple[Detector, ...]:
    return tuple(d for d in secret_detectors() if d.kinds & CREDENTIAL_CATEGORIES)


def credential_spans(
    text: str, *, exclude: frozenset[str] = frozenset()
) -> list[tuple[int, int, str]]:
    """``(start, end, category)`` of each PRP-101 credential match, in order, overlaps joined.

    Low-confidence matches are left out: they are ``sk-`` inside an ordinary slug
    (``disk-encryption-set``), which would damage names and links. ``exclude`` names detector ids
    the caller does not want.
    """
    found = sorted(
        (m.start, m.end, str(m.category))
        for detector in _credential_detectors()
        if detector.detector_id not in exclude
        for m in detector.find(text)
        if m.confidence != "low"
    )
    joined: list[tuple[int, int, str]] = []
    for start, end, category in found:
        if joined and start < joined[-1][1]:
            first = joined[-1]
            joined[-1] = (first[0], max(first[1], end), first[2])
        else:
            joined.append((start, end, category))
    return joined


# --- ``<name with token, secret or password>: value`` --------------------------------------------

_NAME_CHAR: Final = r"[A-Za-z0-9_.-]"
#: A whole name and its separator. The lookbehind enters a name once, at its start, and every
#: run is possessive, so a long name costs one scan.
_NAMED: Final = re.compile(
    rf"(?i)(?<!{_NAME_CHAR})(?P<name>{_NAME_CHAR}++)[\"']?+\s*+[=:]\s*+(?![\[\s])"
)
#: A secret word in the name, followed by nothing or by a ``_``/``.``/``-`` part ("max_tokens"
#: and "token_count" do not name a secret).
_SECRET_NAME: Final = re.compile(
    r"(?i)(?:token|secret|password|apikey|api_key)"
    r"(?![_.-]?(?:count|limit|usage|budget|used|total|max|min)\b)(?=[_.-]|\Z)"
)
#: A name starts at a word boundary, so one glued to a non-ASCII letter ("étoken") does not.
_WORD_BOUNDARY: Final = re.compile(r"\b")
_NAMED_VALUE: Final = re.compile(_VALUE)


def mask_named_secrets(text: str, marker: str) -> str:
    """``my_token = abc`` -> ``my_token = <marker>``; the name and separator are kept."""
    spans: list[Span] = []
    floor = 0
    for named in _NAMED.finditer(text):
        if named.start() < floor:
            continue
        begin = _WORD_BOUNDARY.search(text, named.start(), named.end("name"))
        if begin is None or not _SECRET_NAME.search(named["name"], begin.start() - named.start()):
            continue
        value = _NAMED_VALUE.match(text, named.end())
        if value is not None:
            spans.append(value.span())
            floor = value.end()
    return replace_spans(text, spans, marker)


# --- opaque runs, and the two known shapes that are not key material -----------------------------

_OPAQUE_RUN: Final = re.compile(r"\b[A-Za-z0-9+/_-]{40,}={0,2}")
#: ``neurosphere_core.aggregates.models.aggregate_doc_id``: a digest of bucket and series names.
_AGGREGATE_ID: Final = re.compile(r"agg-[0-9a-f]{40}")
_DOCS_MAX_CHARS: Final = 512
_DOCS_PART: Final = r"[A-Za-z0-9_][A-Za-z0-9._-]{0,127}+"
#: What may follow the base address: directories, a page, an anchor; no query, no userinfo.
_DOCS_TAIL: Final = re.compile(
    rf"(?:{_DOCS_PART}/){{0,12}}+(?:{_DOCS_PART})?+(?:#{_DOCS_PART})?+"
    r"(?=[.:!?]?(?:[\s\"'<>)\]},;\\]|\Z))"
)
_DOCS_WORDS: Final = re.compile(r"[/#._-]+")
#: One word of a page address. A longer run of mixed letters and digits is not a word: a key
#: pasted into a docs address is still replaced.
_DOCS_WORD: Final = re.compile(r"[A-Z]?[a-z]{0,23}|[A-Z]{1,24}|[0-9]{1,10}")
#: A short word that mixes letters and digits ("prp101", "m365", "v2"). A key split by hyphens
#: is made of these, so an address may hold only a few.
_DOCS_MIXED_WORD: Final = re.compile(r"[A-Za-z0-9]{1,10}")
_DOCS_MAX_MIXED: Final = 3


def _is_docs_path(path: str) -> bool:
    mixed = 0
    for word in _DOCS_WORDS.split(path):
        if _DOCS_WORD.fullmatch(word) is not None:
            continue
        mixed += 1
        if mixed > _DOCS_MAX_MIXED or _DOCS_MIXED_WORD.fullmatch(word) is None:
            return False
    return True


def docs_url_spans(text: str, base_url: str) -> list[Span]:
    """Addresses of pages under ``base_url`` that have exactly the shape the docs corpus emits.

    ``base_url`` is the deployment's configured docs address (validated where it is read: https,
    no userinfo, no query). The rest must be a bounded path of words with an optional anchor and
    must end where the address ends. Anything else (a query, ``%`` escapes, userinfo, a segment
    that looks like a key) is not a docs address here.
    """
    base = base_url.rstrip("/") + "/"
    spans: list[Span] = []
    at = text.find(base)
    while at >= 0:
        end = at + len(base)
        tail = _DOCS_TAIL.match(text, end)
        glued = at > 0 and (text[at - 1].isalnum() or text[at - 1] in "+/_-.=%@")
        if (
            tail is not None
            and not glued
            and tail.end() - at <= _DOCS_MAX_CHARS
            and _is_docs_path(tail.group())
        ):
            spans.append((at, tail.end()))
            end = tail.end()
        at = text.find(base, end)
    return spans


def mask_opaque_runs(text: str, marker: str, *, docs_base_url: str | None = None) -> str:
    """Replace runs of 40 or more key characters, except aggregate point ids and docs addresses.

    Both exemptions are exact shapes, and they apply to this rule only: every other rule still
    reads the same text.
    """
    known = docs_url_spans(text, docs_base_url) if docs_base_url else []
    position = 0
    spans: list[Span] = []
    for run in _OPAQUE_RUN.finditer(text):
        start, end = run.span()
        if _AGGREGATE_ID.fullmatch(run.group()) and (start == 0 or text[start - 1] not in "+/-="):
            continue
        while position < len(known) and known[position][1] <= start:
            position += 1
        if position < len(known) and known[position][0] <= start and end <= known[position][1]:
            continue
        spans.append((start, end))
    return replace_spans(text, spans, marker)
