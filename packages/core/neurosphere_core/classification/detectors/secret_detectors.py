"""Credential and secret detectors (PRP-101 item 2).

Every detector here is pure and deterministic, never logs and never raises with text: ``find``
returns offsets and a category only. Credential matches are always replaced (Clarification 3);
``opaque_secret`` reports category ``other`` at low confidence and is also always replaced
(Clarification 9).

Formats are limited to the "Sources" section of ``docs/runbooks/content-classification.md``:
the repo-carried rules (``copilot/models/redaction.py``, ``tests/contracts/validators.py``
``SECRET_TEXT_PATTERNS``) and the verified external formats 1-8. Nothing else is coded.

Spans are chosen so that replacing them with ``[[ns-redacted:<category>]]`` leaves no key
fragment and nothing the PRP-99 ``secret_free_text`` rule rejects: a URL with userinfo is
spanned from the scheme through the ``@``; a connection string, SAS token or SAS URL is spanned
as the whole delimited token; labelled values (``Bearer``, ``password=``, ``api-key:``) keep
the label and span the value. No detector matches a placeholder (idempotence).

Linear time: every pattern starts at a literal, is anchored by a negative lookbehind so a run
is scanned once, or uses bounded quantifiers; expansion to token boundaries is done in code and
never rescans a region already covered.

Whole values: the labelled patterns match the head of a value (at most ``_HEAD_CHARS``
characters), which finds the label and judges the value. Code then extends the span to the end
of the value, however far (``_ValueEnds``), so the patterns stay bounded and no part of a long
credential is left behind. The search goes on from the end of the head, not of the extension,
so a label inside the rest of a long value is still looked at.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import replace
from typing import Final

from neurosphere_core.classification.models import (
    PLACEHOLDER_RE,
    Category,
    Confidence,
    Match,
)
from neurosphere_core.classification.protocol import Detector

__all__ = [
    "BearerTokenDetector",
    "CloudAccessKeyDetector",
    "ConnectionStringDetector",
    "JwtDetector",
    "OpaqueSecretDetector",
    "PasswordAssignmentDetector",
    "PrivateKeyDetector",
    "UrlWithCredentialsDetector",
    "VendorApiKeyDetector",
    "secret_detectors",
]

_VERSION: Final = "1.0.0"
#: Detectors whose labelled values are spanned whole whatever their length.
_WHOLE_VALUE_VERSION: Final = "1.0.2"
#: Detectors changed by issues 389 and 409. The set version does not move: capture policies name
#: it, and one that names another version captures nothing until it is approved again.
_PATCHED_VERSION: Final = "1.0.1"
#: Most characters (or two-character escapes) of a value the labelled patterns match.
_HEAD_CHARS: Final = 512
_PLACEHOLDER_START: Final = "[[ns-redacted:"


class _Base:
    """Shared attributes; subclasses set the id, category, confidence and ``find``."""

    detector_id: str = ""
    version: str = _VERSION
    kinds: frozenset[str] = frozenset()
    always_redact: bool = True
    _category: Category = "other"
    _confidence: Confidence = "high"
    _sensitivity: str | None = None

    def _match(self, start: int, end: int) -> Match:
        return Match(
            start=start,
            end=end,
            category=self._category,
            confidence=self._confidence,
            detector_id=self.detector_id,
            sensitivity_category=self._sensitivity,
        )

    def __repr__(self) -> str:
        return f"{type(self).__name__}(detector_id={self.detector_id!r})"


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Sorted spans, overlapping ones joined (spans that only touch stay separate)."""
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


# --- private_key -------------------------------------------------------------------------

_PEM_BEGIN: Final = re.compile(r"-{5}BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-{5}")
_PEM_END: Final = re.compile(r"-{5}END [A-Z0-9 ]{0,40}PRIVATE KEY-{5}")


class PrivateKeyDetector(_Base):
    """``-----BEGIN ... PRIVATE KEY-----`` through the matching END line, else to end of text."""

    detector_id = "private_key"
    kinds = frozenset({"private_key"})
    _category = "private_key"

    def find(self, text: str) -> tuple[Match, ...]:
        out: list[Match] = []
        pos = 0
        while True:
            begin = _PEM_BEGIN.search(text, pos)
            if begin is None:
                break
            end = _PEM_END.search(text, begin.end())
            stop = len(text) if end is None else end.end()
            out.append(self._match(begin.start(), stop))
            if end is None:
                break
            pos = stop
        return tuple(out)


# --- jwt ---------------------------------------------------------------------------------

#: Whole base64url runs (lookbehind: a run is entered once at its start; possessive runs never
#: give back). The ``eyJ`` header is checked in code, so ``x``/``token_`` glued in front of a
#: token does not hide it (``secret_free_text`` has no left boundary either).
_JWT: Final = re.compile(
    r"(?<![A-Za-z0-9_-])(?P<head>[A-Za-z0-9_-]{7,}+)\.[A-Za-z0-9_-]{4,}+(?:\.[A-Za-z0-9_-]*+)?"
)
_JWT_HEADER: Final = "eyJ"
_JWT_MIN_HEADER_TAIL: Final = 4


class JwtDetector(_Base):
    """``eyJ`` header, payload and optional signature (base64url segments).

    The span starts at the first ``eyJ`` of the first segment that holds ``eyJ`` plus at least
    4 more characters. A rejected candidate is retried from its second segment, so a JWT glued
    after ``name.part.`` is still found; each segment is scanned a bounded number of times.
    """

    detector_id = "jwt"
    kinds = frozenset({"jwt"})
    _category = "jwt"

    def find(self, text: str) -> tuple[Match, ...]:
        out: list[Match] = []
        pos = 0
        while True:
            m = _JWT.search(text, pos)
            if m is None:
                break
            head = m.group("head")
            at = head.find(_JWT_HEADER)
            if at >= 0 and len(head) - at - len(_JWT_HEADER) >= _JWT_MIN_HEADER_TAIL:
                out.append(self._match(m.start() + at, m.end()))
                pos = m.end()
            else:
                pos = m.end("head") + 1
        return tuple(out)


# --- bearer_token ------------------------------------------------------------------------

#: The span is the token only; the word ``Bearer`` is kept. The token class excludes ``[``, so
#: ``Bearer [[ns-redacted:...]]`` matches neither here nor in ``secret_free_text``. No left
#: boundary and an unbounded possessive blank run, mirroring ``secret_free_text``. The run also
#: accepts JSON-escaped whitespace (``\t``, ``\n``, ``\r``, ``\ ``, ``\u0009``, `` ``, with
#: up to 8 backslashes for text encoded more than once): every item starts with a blank or a
#: backslash run and the run is possessive, so it is still scanned once.
#: ``Bearer:token``, ``bearer=token`` and ``"bearer": "token"`` count too. So does a token on the
#: next line, when it holds something a word of prose does not (``_TOKEN_MARK``).
_BLANK: Final = r"(?:\s|\\{1,8}+(?:[tnr ]|u0009|u000a|u000d|u0020))"
_BEARER: Final = re.compile(
    rf"(?i)bearer(?P<gap>{_BLANK}++|[\"']?+{_BLANK}*+[:=]{_BLANK}*+[\"']?+)"
    r"(?P<token>[A-Za-z0-9._~+/=-]{8,}+)"
)
_LINE_END: Final = re.compile(r"[\r\n\v\f]|\\[nr]|\\u000[ad]", re.IGNORECASE)
_TOKEN_MARK: Final = re.compile(r"[0-9_~+/=]|[a-z][A-Z]")


class BearerTokenDetector(_Base):
    """Case-insensitive ``bearer`` plus a token of 8 or more token characters."""

    detector_id = "bearer_token"
    version = _PATCHED_VERSION
    kinds = frozenset({"bearer_token"})
    _category = "bearer_token"

    def find(self, text: str) -> tuple[Match, ...]:
        return tuple(
            self._match(m.start("token"), m.end("token"))
            for m in _BEARER.finditer(text)
            if _LINE_END.search(m["gap"]) is None or _TOKEN_MARK.search(m["token"]) is not None
        )


# --- cloud_access_key --------------------------------------------------------------------

#: No left boundary, mirroring ``secret_free_text`` (recall first).
_AWS: Final = re.compile(r"(?:AKIA|ASIA)[A-Z0-9]{16}")


class CloudAccessKeyDetector(_Base):
    """AWS access key ids: ``AKIA`` or ``ASIA`` plus 16 uppercase letters or digits."""

    detector_id = "cloud_access_key"
    kinds = frozenset({"cloud_access_key"})
    _category = "cloud_access_key"

    def find(self, text: str) -> tuple[Match, ...]:
        return tuple(self._match(m.start(), m.end()) for m in _AWS.finditer(text))


# --- vendor_api_key ----------------------------------------------------------------------

#: GitHub prefixes take any length (``ghs_APPID_JWT`` stateless tokens contain ``_`` and ``.``).
_GITHUB: Final = re.compile(r"gh[pousr]_[A-Za-z0-9_.-]{16,}|github_pat_[A-Za-z0-9_]{16,}")
#: ``sk``/``pk`` keys need a left boundary (``task-``, ``disk-`` are not keys) and, checked in
#: code, a digit or uppercase letter in the body (``pk_customer_order_id`` is a column name).
_SK_PK: Final = re.compile(r"(?<![A-Za-z0-9])(?:sk|pk)[-_](?P<body>[A-Za-z0-9_-]{16,})")
#: The ``secret_free_text`` ``sk-`` rule, mirrored exactly (no left boundary, no case gate), so
#: no output that rule rejects survives. It also hits ``disk-encryption-...`` style slugs, so
#: matches only this rule finds are reported at low confidence (accepted over-redaction).
_SK_DASH: Final = re.compile(r"sk-[A-Za-z0-9_-]{20,}+")
#: An ``sk_``/``pk_`` key glued to a letter or digit. ``task_``, ``disk_`` and ``desk_`` names
#: end the same way, so the body must hold a run of 16 characters with both cases and a digit.
_SK_PK_GLUED: Final = re.compile(
    r"(?<=[A-Za-z0-9])(?:sk|pk)[-_](?:(?:live|test|prod|proj)[-_])?+"
    r"(?P<body>[A-Za-z0-9]{16,}+)[A-Za-z0-9_-]*+"
)
#: No left boundary: no word ends in ``xoxb-``.
_SLACK: Final = re.compile(r"xox[bap][-_][A-Za-z0-9_-]{16,}")
#: Header and query-parameter context (source 6). The value is spanned, the label kept; a bare
#: 32-hex string is never matched. The value class excludes ``[`` (placeholders). A value that
#: fills the bound is extended with ``_KEY_RUN``.
_KEY_CONTEXT: Final = re.compile(
    r"(?i)(?:ocp-apim-subscription-key|subscription-key|api-key)[\"']?[ \t]{0,4}[:=]"
    r"[ \t]{0,4}[\"']?(?P<value>[A-Za-z0-9%+/=_-]{16,512})"
)
_KEY_RUN: Final = re.compile(r"[A-Za-z0-9%+/=_-]*+")
_UPPER_OR_DIGIT: Final = re.compile(r"[A-Z0-9]")


def _mixed_case_digit(run: str) -> bool:
    return (
        any(c.isupper() for c in run)
        and any(c.islower() for c in run)
        and any(c.isdigit() for c in run)
    )


class VendorApiKeyDetector(_Base):
    """GitHub tokens, ``sk-``/``sk_``/``pk_`` keys, Slack ``xox[bap]`` tokens and
    ``api-key`` / ``Ocp-Apim-Subscription-Key`` / ``subscription-key`` values."""

    detector_id = "vendor_api_key"
    version = _WHOLE_VALUE_VERSION
    kinds = frozenset({"vendor_api_key"})
    _category = "vendor_api_key"

    def find(self, text: str) -> tuple[Match, ...]:
        spans: set[tuple[int, int]] = set()
        for m in _GITHUB.finditer(text):
            end = m.end()
            while end > m.start() and text[end - 1] == ".":  # a sentence full stop
                end -= 1
            spans.add((m.start(), end))
        spans.update(
            (m.start(), m.end())
            for m in _SK_PK.finditer(text)
            if _UPPER_OR_DIGIT.search(m.group("body"))
        )
        spans.update(m.span() for m in _SK_PK_GLUED.finditer(text) if _mixed_case_digit(m["body"]))
        spans.update((m.start(), m.end()) for m in _SLACK.finditer(text))
        spans.update(self._key_context_spans(text))
        low = {(m.start(), m.end()) for m in _SK_DASH.finditer(text)} - spans
        out = [self._match(s, e) for s, e in spans]
        out.extend(self._low(s, e) for s, e in low)
        return tuple(sorted(out, key=lambda m: (m.start, m.end)))

    @staticmethod
    def _key_context_spans(text: str) -> list[tuple[int, int]]:
        spans: list[tuple[int, int]] = []
        reach = 0  # end of the last extended run: every offset before it is in that run
        for m in _KEY_CONTEXT.finditer(text):
            start, end = m.span("value")
            if end - start >= _HEAD_CHARS:
                if end >= reach:
                    run = _KEY_RUN.match(text, end)
                    reach = end if run is None else run.end()
                end = reach
            spans.append((start, end))
        return _merge(spans)

    def _low(self, start: int, end: int) -> Match:
        return Match(
            start=start,
            end=end,
            category=self._category,
            confidence="low",
            detector_id=self.detector_id,
            sensitivity_category=self._sensitivity,
        )


# --- connection_string -------------------------------------------------------------------

#: Anchors that carry key material. ``SharedAccessSignature sr=`` is the Event Hubs SAS token;
#: ``sig=`` is a storage or Event Hubs SAS signature (Clarification 10); like
#: ``secret_free_text`` it has no left boundary (``xsig=...`` is still a signature). The ``=`` may
#: be URL-encoded, once or twice (``sig%3D``, ``AccountKey%253D``).
_CONN_ANCHOR: Final = re.compile(
    r"(?i)(?:AccountKey|SharedAccessKey|SharedAccessSignature)"
    r"(?:[ \t]{0,2}=[ \t]{0,2}|%(?:25)?3D)"
    r"|SharedAccessSignature[ \t]{1,4}(?=sr=)"
    r"|sig(?:=|%(?:25)?3D)"
)
#: Characters that end a connection-string token (whitespace, quotes, brackets, comma).
_TOKEN_STOP: Final = frozenset(" \t\r\n\f\v\"'`<>()[]{},")
_LEFT_EXPANSION_LIMIT: Final = 2048
_MIN_VALUE_CHARS: Final = 8


class ConnectionStringDetector(_Base):
    """Azure Storage, Event Hubs and Service Bus connection strings, ``AccountKey=`` and
    ``SharedAccessKey=`` assignments, Event Hubs SAS tokens and SAS ``sig=`` values.

    The span is the whole delimited token around the key material (a full connection string or
    SAS URL is one span), so no key fragment and no ``sig=`` survives redaction. The value must
    be at least 8 token characters; a placeholder value is empty (``[`` stops it).
    """

    detector_id = "connection_string"
    version = _PATCHED_VERSION
    kinds = frozenset({"connection_string"})
    _category = "connection_string"

    def find(self, text: str) -> tuple[Match, ...]:
        out: list[Match] = []
        floor = 0  # nothing before this offset is re-spanned
        pos = 0
        size = len(text)
        while True:
            anchor = _CONN_ANCHOR.search(text, pos)
            if anchor is None:
                break
            value_end = anchor.end()
            while value_end < size and text[value_end] not in _TOKEN_STOP:
                value_end += 1
            if value_end - anchor.end() < _MIN_VALUE_CHARS:
                pos = anchor.end()
                continue
            start = anchor.start()
            limit = max(floor, start - _LEFT_EXPANSION_LIMIT)
            while start > limit and text[start - 1] not in _TOKEN_STOP:
                start -= 1
            out.append(self._match(start, value_end))
            floor = pos = value_end
        return tuple(out)


# --- url_with_credentials ----------------------------------------------------------------

_SCHEME_SEP: Final = re.compile(r"://")
_SCHEME_CHARS: Final = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+.-"
)
_ASCII_LETTERS: Final = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
_SCHEME_MAX: Final = 32
#: Userinfo after ``://``: optional user (may hold a raw ``@``, as in the Azure Database for
#: PostgreSQL single-server ``user@server`` login), ``:``, then the password through the last
#: ``@`` before a ``/`` or whitespace. Unbounded but linear: the user run is possessive and
#: stops at ``:``; the password run stops at ``/`` and whitespace, which end the region, and
#: backtracks at most once over it to the last ``@``.
_USERINFO: Final = re.compile(r"(?P<user>[^\s/:]*+):[^\s/]+@")
#: Userinfo without a password (``https://<token>@host``): the whole of it can be the credential.
_USER_ONLY: Final = re.compile(r"(?P<user>[^\s/:?#@\"'<>\[\]]++)@(?=[A-Za-z0-9])")
#: Schemes that put a container name before the ``@`` (``abfss://<container>@<account>...``).
_CONTAINER_SCHEMES: Final = frozenset({"abfs", "abfss", "wasb", "wasbs"})
#: The fixed login of every git-over-SSH address; it is not an account name.
_GIT_SCHEMES: Final = frozenset({"ssh", "git", "git+ssh"})


def _names_no_account(scheme: str, user: str) -> bool:
    scheme = scheme.lower()
    return scheme in _CONTAINER_SCHEMES or (scheme in _GIT_SCHEMES and user == "git")


class UrlWithCredentialsDetector(_Base):
    """``scheme://user:password@`` and ``scheme://token@``; the span runs from the scheme through
    the ``@``. Without a password the confidence is medium: it can be a plain account name."""

    detector_id = "url_with_credentials"
    version = _PATCHED_VERSION
    kinds = frozenset({"url_with_credentials"})
    _category = "url_with_credentials"

    def find(self, text: str) -> tuple[Match, ...]:
        out: list[Match] = []
        floor = 0
        for sep in _SCHEME_SEP.finditer(text):
            if sep.start() < floor:
                continue
            start = sep.start()
            limit = max(floor, start - _SCHEME_MAX)
            while start > limit and text[start - 1] in _SCHEME_CHARS:
                start -= 1
            while start < sep.start() and text[start] not in _ASCII_LETTERS:
                start += 1
            if start >= sep.start():
                continue
            info = _USERINFO.match(text, sep.end())
            if info is not None:
                if PLACEHOLDER_RE.fullmatch(text, sep.end(), info.end() - 1):
                    continue  # the whole userinfo is already a placeholder
                out.append(self._match(start, info.end()))
                floor = info.end()
                continue
            login = _USER_ONLY.match(text, sep.end())
            if login is None or _names_no_account(text[start : sep.start()], login["user"]):
                continue
            out.append(replace(self._match(start, login.end()), confidence="medium"))
            floor = login.end()
        return tuple(out)


# --- password_assignment -----------------------------------------------------------------

_KW_PATTERN: Final = (
    r"password|passwd|passphrase|passcode|pwd|\bpin|secret|token"
    r"|api[_-]?key|apikey|access[_-]?key|private[_-]?key"
)
#: A value: a quoted string (backslash escapes and doubled quotes stay inside it, so
#: ``"two \"quoted\" words"`` and ``'it''s'`` are spanned whole; a plain quoted run is the
#: fallback for a trailing backslash) or an unquoted run. Each repeated item is a single
#: character or a fixed two-character pair, so the bounded repetition never nests.
#: The bound is ``_HEAD_CHARS``; ``_ValueEnds`` finds the end of a longer value.
_VALUE_PATTERN: Final = (
    r"\"(?:[^\"\\\r\n]|\\[^\r\n]|\"\"){1,512}\"|'(?:[^'\\\r\n]|\\[^\r\n]|''){1,512}'"
    r"|\"[^\"\r\n]{1,512}\"|'[^'\r\n]{1,512}'|[^\s\"'{\[][^\s\"']{0,511}"
)
#: A value in JSON-escaped quotes (``\"v\"``, ``\\\"v\\\"``: JSON inside a JSON string, as in
#: LLM tool-call arguments), spanned through the closing escaped quote. The body stops at the
#: first backslash run followed by the quote; each body item is a character or a possessive
#: backslash run plus one character, so the bounded repetition never nests.
_ESCAPED_QUOTED: Final = (
    r"\\{1,8}+\"(?:[^\\\"\r\n]|\\++[^\\\"\r\n]){1,512}+\\{1,8}+\""
    r"|\\{1,8}+'(?:[^\\'\r\n]|\\++[^\\'\r\n]){1,512}+\\{1,8}+'"
)
#: The opening quote of a value no pattern above matches: it is longer than the bound, has no
#: closing quote, or is empty. Always the last alternative, so it never replaces a match.
_OPEN_QUOTE: Final = r"(?P<open>[\"'])"
#: An optional (possibly escaped) quote closing a quoted label: ``"password"``, ``\"password\"``.
_LABEL_QUOTE: Final = r"(?:\\{0,8}+[\"'])?"
#: Assignment and comparison operators, longest first so ``==`` is never read as ``=`` plus a
#: value ``=``: ``=``, ``:``, ``:=`` (Go, Pascal), ``=>`` (PHP, Ruby, Perl), ``->``/``<-``
#: (R and others), ``==``/``===``/``!=`` (comparisons in code).
#: Atomic: once ``=>`` matched, ``=`` plus the value ``>`` is never tried instead (that would
#: re-detect ``password => [[ns-redacted:...]]``).
_OPERATOR: Final = r"(?>===|==|!=|:=|=>|->|<-|[=:])"
_OPERATOR_CHARS: Final = "=:!<>-"
#: One label character; a ``-`` that starts ``->`` ends the label (``db_password->v``), so the
#: possessive label runs below never swallow the operator.
_LABEL_CHAR: Final = r"(?:[A-Za-z0-9_.]|-(?!>))"
#: Credential phrasing. The label is kept, the value spanned. ``suffix`` is a ``_``/``.``/``-``
#: segment or a camelCase word (``tokenValue``); ``max_tokens`` never matches because ``s``
#: is neither. Quantifiers are bounded; the suffix is possessive (no separator character can
#: occur in it, so giving back characters could never let the separator match).
_ASSIGNMENT: Final = re.compile(
    rf"(?i)(?P<kw>{_KW_PATTERN})"
    rf"(?P<suffix>(?:[_.]|-(?!>)){_LABEL_CHAR}{{0,40}}+|(?-i:[A-Z]){_LABEL_CHAR}{{0,40}}+)?"
    rf"(?P<sep>{_LABEL_QUOTE}"
    rf"(?:[ \t]{{0,4}}+{_OPERATOR}[ \t]{{0,4}}+|[ \t]{{1,4}}is[ \t]{{1,4}}))"
    rf"(?:(?P<value>{_ESCAPED_QUOTED}|{_VALUE_PATTERN})|{_OPEN_QUOTE})"
)
_KW: Final = re.compile(rf"(?i){_KW_PATTERN}")
#: A label word (bare, quoted or escaped-quoted) followed by an assignment operator, matched
#: where a value starts: ``password: client_secret = 'v'`` names a second label, not the value.
_CHAIN_LABEL: Final = re.compile(
    r"(?:\\{0,8}+\"(?P<dq>[A-Za-z0-9_.-]{1,64}+)\\{0,8}+\""
    r"|\\{0,8}+'(?P<sq>[A-Za-z0-9_.-]{1,64}+)\\{0,8}+'"
    rf"|(?P<bare>{_LABEL_CHAR}{{1,64}}+))[ \t]{{0,4}}{_OPERATOR}"
)
#: A command-line flag and its blank-separated value: ``--password v``, ``--client-secret v``,
#: ``--api-key v``, PowerShell ``-Password v`` / ``-ClientSecret v``. The flag word is checked
#: in code (``_is_credential_word``), so ``--max-tokens``/``--token-count`` are not credentials.
#: The value never starts with ``--`` (the next long flag), ``=`` or ``:`` (an assignment the
#: assignment pattern spans); a single ``-`` may start it (``-Password -x7Q...``; a following
#: PowerShell switch is over-redacted). The literal leading ``-`` lets the engine skip to
#: dashes; the lookbehind enters a dash run once; every run is possessive.
_FLAG: Final = re.compile(
    r"-(?<![A-Za-z0-9_.-]-)-?+(?P<flag>[A-Za-z][A-Za-z0-9_-]{0,63}+)[ \t]{1,4}+"
    rf"(?:(?P<value>{_ESCAPED_QUOTED}"
    r"|\"(?:[^\"\\\r\n]|\\[^\r\n]|\"\"){1,512}\"|'(?:[^'\\\r\n]|\\[^\r\n]|''){1,512}'"
    r"|\"[^\"\r\n]{1,512}\"|'[^'\r\n]{1,512}'|(?:[^\s\"'{\[=:-]|-(?![-\s]))[^\s\"']{0,511})"
    rf"|{_OPEN_QUOTE})"
)
_CHAIN_VALUE: Final = re.compile(rf"[ \t]{{0,4}}(?P<value>{_ESCAPED_QUOTED}|{_VALUE_PATTERN})")
_CHAIN_MAX_BLANKS: Final = 4
#: A value's opening quote with its backslashes (none for a plain quote).
_VALUE_OPENING: Final = re.compile(r"(?P<escape>\\{0,8}+)(?P<quote>[\"'])")
_BARE_RUN: Final = re.compile(r"[^\s\"']*+")
_LINE_BREAK: Final = re.compile(r"[\r\n]")
_QUOTES: Final = "\"'"
#: What can follow a closing quote: a blank or the punctuation that ends a value or a clause.
_AFTER_QUOTE: Final = frozenset(" \t\f\v,;:.)]}>&|")
_IS_ALLOWED: Final = frozenset({"password", "passwd", "passphrase", "passcode", "pwd", "pin"})
#: Label words that name metadata about a credential, not the credential (``token_count``).
_NON_SECRET_SUFFIX: Final = frozenset(
    {
        "count",
        "counts",
        "limit",
        "limits",
        "usage",
        "budget",
        "used",
        "total",
        "max",
        "min",
        "type",
        "types",
        "expiry",
        "expires",
        "expiration",
        "ttl",
        "length",
        "len",
        "size",
        "name",
        "names",
        "id",
        "ids",
        "url",
        "uri",
        "endpoint",
        "path",
        "file",
        "version",
        "kind",
        "format",
    }
)
#: ``max_token``, ``prompt_token``: token-accounting labels, never credentials.
_TOKEN_COUNTER_PREFIX: Final = re.compile(
    r"(?:max|min|num|total|prompt|completion|input|output|cached|reasoning|context)[_.-]?$"
)
_LABEL_CHARS: Final = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")
_SEGMENT_SPLIT: Final = re.compile(r"[_.-]")
_FIRST_WORD: Final = re.compile(r"[A-Z]?[a-z0-9]+|[A-Z0-9]+")
_EMPTY_VALUES: Final = frozenset({"null", "none", "true", "false", "undefined"})
_SHORT_NUMBER: Final = re.compile(r"[0-9]{1,6}")


class _ValueEnds:
    """Where the values in one text really end, for values longer than ``_HEAD_CHARS``.

    - Bare value: the next whitespace or quote.
    - Quoted value: its closing quote. A quote that is escaped (an odd backslash run before it)
      or doubled is part of the value.
    - Value in JSON-escaped quotes: the escaped quote of the same nesting level. A deeper one is
      part of the value; a shallower one ends the string around it, so the value stops there.
    - No closing quote before the line break or the end of the text (a truncated or badly
      escaped value): the rest of that line. Nothing tells where such a value stops, and it may
      hold blanks, so text after it on the line is redacted too rather than risk a residue.

    A value of ``_HEAD_CHARS`` characters or fewer keeps the end the patterns gave it, except one
    in JSON-escaped quotes that holds an escaped quote of its own: the patterns end it there, so it
    goes on to the closing quote of its own level.

    Linear: line ends and bare runs are remembered, and a scan for a closing quote stops at the
    next opening quote of the same kind and level, because that quote closes it as well. So
    scans of one kind never overlap, and there are nine levels for each of the two quotes.
    """

    __slots__ = ("_bare_end", "_bare_start", "_line_end", "_line_start", "_text")

    def __init__(self, text: str) -> None:
        self._text = text
        self._line_start = 0
        self._line_end = -1
        self._bare_start = 0
        self._bare_end = -1

    def end(self, start: int, matched: int) -> int:
        """End of the value that starts at ``start``; at least ``matched`` (its matched end)."""
        line_end = self._end_of_line(start)
        opening = _VALUE_OPENING.match(self._text, start)
        if opening is not None and opening["escape"]:
            body, level = opening.end(), len(opening["escape"])
            close, stop = self._escaped_close(body, line_end, opening["quote"], level)
            if stop > close:  # a certain closing quote, not a cut-off value
                return max(matched, stop)
        if line_end - start <= _HEAD_CHARS:
            return matched
        if opening is None:
            return self._bare(matched) if matched - start >= _HEAD_CHARS else matched
        body, quote, level = opening.end(), opening["quote"], len(opening["escape"])
        if level:
            close, stop = self._escaped_close(body, line_end, quote, level)
        else:
            close, stop = self._plain_close(body, line_end, quote)
            if close == line_end and self._closed_before_text(start, matched, line_end):
                return matched
        return max(matched, stop) if close - body > _HEAD_CHARS else matched

    def _end_of_line(self, start: int) -> int:
        if not self._line_start <= start <= self._line_end:
            found = _LINE_BREAK.search(self._text, start)
            self._line_start = start
            self._line_end = len(self._text) if found is None else found.start()
        return self._line_end

    def _bare(self, matched: int) -> int:
        if not self._bare_start <= matched <= self._bare_end:
            self._bare_start = matched
            run = _BARE_RUN.match(self._text, matched)
            self._bare_end = matched if run is None else run.end()
        return self._bare_end

    def _backslashes(self, floor: int, at: int) -> int:
        """Length of the backslash run that ends at ``at`` and starts at ``floor`` or later."""
        start = at
        while start > floor and self._text[start - 1] == "\\":
            start -= 1
        return at - start

    def _plain_close(self, body: int, line_end: int, quote: str) -> tuple[int, int]:
        """(end of the value's text, end of its span) for a value in plain quotes."""
        text = self._text
        floor = body  # escapes and doubled quotes before this offset are consumed
        while (at := text.find(quote, floor, line_end)) >= 0:
            if self._backslashes(floor, at) % 2:
                floor = at + 1
            elif text.startswith(quote * 2, at):
                floor = at + 2
            else:
                return at, at + 1
        return line_end, line_end

    def _escaped_close(self, body: int, line_end: int, quote: str, level: int) -> tuple[int, int]:
        """As ``_plain_close`` for an opening quote behind ``level`` backslashes.

        Encoding a string as JSON once more turns ``n`` backslashes and a quote into ``2n + 1``
        backslashes and a quote, and every backslash inside the value into ``level + 1`` times
        two. So the run before the value's own closing quote is ``level`` plus an even multiple
        of ``level + 1``, before a quote inside the value an odd multiple, and anything else
        belongs to a string around the value.
        """
        floor = body
        while (at := self._text.find(quote, floor, line_end)) >= 0:
            run = self._backslashes(floor, at)
            steps, other = divmod(run - level, level + 1)
            if run < level or other:
                return at, at
            if steps % 2 == 0:
                return at, at + 1
            floor = at + 1
        return line_end, line_end

    def _closed_before_text(self, start: int, matched: int, line_end: int) -> bool:
        """The line holds no certain closing quote, but the pattern ended at a likely one.

        ``'C:\\dir\\' and more``: a quote after a backslash that is followed by a blank or
        punctuation closes the value, so the text after it is kept.
        """
        text = self._text
        if matched <= start or text[matched - 1] not in _QUOTES:
            return False
        while matched < line_end and text[matched] in _QUOTES:
            matched += 1
        return matched >= line_end or text[matched] in _AFTER_QUOTE


def _is_metadata_label(text: str, kw_start: int, kw: str, suffix: str | None) -> bool:
    if suffix:
        segment = _SEGMENT_SPLIT.split(suffix.lstrip("_.-"), maxsplit=1)[0]
        word = _FIRST_WORD.match(segment)
        if word is not None and word.group().lower() in _NON_SECRET_SUFFIX:
            return True
    if kw == "token":
        start = kw_start
        limit = max(0, kw_start - 40)
        while start > limit and text[start - 1] in _LABEL_CHARS:
            start -= 1
        if _TOKEN_COUNTER_PREFIX.search(text[start:kw_start].lower()):
            return True
    return False


class PasswordAssignmentDetector(_Base):
    """``password=``, ``pwd:``, ``client_secret:``, ``AppSecret=``, ``api_key=``, ``token=``
    and similar phrasing with any of ``=``, ``:``, ``:=``, ``=>``, ``->``, ``<-``, ``==``,
    ``===``, ``!=``; ``password is X`` for the password words; command-line flags
    (``--password v``, ``--client-secret v``, ``-ClientSecret v``). Spans the value only.
    A credential label followed by an arrow in prose (``password -> reset``) spans the next
    word: over-redaction accepted. JSON-escaped quotes (``\\"client_secret\\": \\"v\\"``, JSON
    inside a JSON string) count as quotes around both the label and the value.

    Not credentials: labels whose suffix names metadata (``token_count``, ``secret_name``,
    ``token_limit``), token-accounting labels (``max_token``, ``prompt_tokens``), a ``token``
    value of 6 digits or fewer, ``null``/``true``/``false``-style values and placeholders.

    Chained labels (``password: client_secret = 'v'``, any depth) are spanned from the first
    value through the innermost value, so the inner label is replaced too (over-redaction
    accepted over leaking the value). Quoted values keep escaped and doubled quotes inside.

    A value of any length is spanned whole; ``_ValueEnds`` states where a long one ends.
    """

    detector_id = "password_assignment"
    version = _WHOLE_VALUE_VERSION
    kinds = frozenset({"password_assignment"})
    _category = "password_assignment"
    _confidence = "medium"

    def find(self, text: str) -> tuple[Match, ...]:
        ends = _ValueEnds(text)
        spans, extended = self._assignment_spans(text, ends)
        flags = self._flag_spans(text, ends)
        if flags or extended:  # assignment spans alone are already ordered and disjoint
            spans = _merge(spans + extended + flags)
        return tuple(self._match(s, e) for s, e in spans)

    def _assignment_spans(
        self, text: str, ends: _ValueEnds
    ) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
        """Spans of the matched heads, and the longer spans of the values that go past them."""
        out: list[tuple[int, int]] = []
        extended: list[tuple[int, int]] = []
        pos = 0
        while True:
            m = _ASSIGNMENT.search(text, pos)
            if m is None:
                break
            if m["open"] is not None:
                start = m.start("open")
                if self._accepted(text, m) and (end := ends.end(start, start)) > start:
                    extended.append((start, end))
                pos = start  # no label starts between the match and its value
            elif self._accepted(text, m):
                start = m.start("value")
                end, value_start = _chain_end(text, start, m.end("value"))
                out.append((start, end))
                whole = ends.end(value_start, end)
                if value_start != start:
                    # The first value can go on past the innermost one, or hold one that no
                    # pattern matches (``password:token={...``). Judged by its own matched end:
                    # ``end`` would make a long chain of labels look like a long value.
                    whole = max(whole, ends.end(start, m.end("value")))
                if whole > end:
                    extended.append((start, whole))
                pos = end
            elif (label := _chain_label(text, m.start("value"))) is not None:
                # The outer label is not a credential, but its "value" is a label: rescan from
                # the first credential label in the chain so it is judged on its own.
                pos = _first_credential_label(text, label)
            else:
                pos = m.end()
        return out, extended

    @staticmethod
    def _flag_spans(text: str, ends: _ValueEnds) -> list[tuple[int, int]]:
        """``--password v`` and ``-ClientSecret v``: the flag is kept, the value spanned."""
        out: list[tuple[int, int]] = []
        seen: dict[str, bool] = {}
        pos = 0
        while True:
            m = _FLAG.search(text, pos)
            if m is None:
                break
            flag = m.group("flag")
            if flag not in seen:
                seen[flag] = _is_credential_word(flag)
            token = "token" in flag.lower()
            start, matched = _value_span(m)
            pos = start  # an unmatched or rejected value may hold the next flag
            if seen[flag] and _value_accepted(_value_head(text, m), is_token=token):
                end = ends.end(start, matched)
                if end > start:
                    out.append((start, end))
                pos = matched
        return out

    @staticmethod
    def _accepted(text: str, m: re.Match[str]) -> bool:
        kw = m.group("kw").lower()
        if "is" in m.group("sep").lower() and kw not in _IS_ALLOWED:
            return False
        if _is_metadata_label(text, m.start("kw"), kw, m.group("suffix")):
            return False
        return _value_accepted(_value_head(text, m), is_token=kw == "token")


def _value_span(m: re.Match[str]) -> tuple[int, int]:
    """The matched value; empty, at the opening quote, when only that quote matched."""
    return m.span("value") if m["open"] is None else (m.start("open"), m.start("open"))


def _value_head(text: str, m: re.Match[str]) -> str:
    """The matched value, or the start of a quoted one that no value pattern matched."""
    if m["open"] is None:
        return m["value"]
    return text[m.start("open") : m.start("open") + _HEAD_CHARS]


def _value_accepted(value: str, *, is_token: bool) -> bool:
    """Not a placeholder, not ``null``/``true``-style, not a short ``token`` count."""
    bare = value.strip("\\") if value[0] == "\\" else value
    bare = bare[1:-1] if bare[:1] in ('"', "'") and len(bare) > 1 else bare
    bare = bare.strip("\\")
    # ``password:=[[ns-redacted:...]]`` can also be read as ``:`` plus the value ``=[[...``.
    if bare.lstrip(_OPERATOR_CHARS).startswith(_PLACEHOLDER_START):
        return False
    if bare.rstrip(",;)]}").lower() in _EMPTY_VALUES:  # ``"password": null,`` in JSON
        return False
    return not (is_token and _SHORT_NUMBER.fullmatch(bare))


def _chain_label(text: str, start: int) -> re.Match[str] | None:
    """A credential label plus ``=``/``:`` starting at ``start`` (a value that is a label)."""
    label = _CHAIN_LABEL.match(text, start)
    if label is None:
        return None
    word = label.group("dq") or label.group("sq") or label.group("bare") or ""
    return label if _KW.search(word) else None


def _next_chain_label(text: str, label: re.Match[str]) -> re.Match[str] | None:
    pos = label.end()
    blanks = pos + _CHAIN_MAX_BLANKS
    while pos < blanks and pos < len(text) and text[pos] in " \t":
        pos += 1
    return _chain_label(text, pos)


def _is_credential_word(word: str) -> bool:
    """The label word names a credential (``client_secret``), not metadata (``token_count``).

    A chain label is preceded by an operator, blank or quote, never a label character, so the
    metadata check sees the word alone and the answer depends on the word only (cacheable per
    call; nothing derived from the text outlives ``find``).
    """
    for kw in _KW.finditer(word):
        suffix = word[kw.end() :]
        if suffix and not (suffix[0] in "_.-" or suffix[0].isupper()):
            continue  # ``max_tokens``: the assignment pattern never matches here
        if not _is_metadata_label(word, kw.start(), kw.group().lower(), suffix or None):
            return True
    return False


def _first_credential_label(text: str, label: re.Match[str]) -> int:
    """Start of the first credential label in the chain that begins with ``label``, else the
    end of the chain's last label (nothing in the chain is a credential label)."""
    seen: dict[str, bool] = {}
    current: re.Match[str] | None = label
    last = label
    while current is not None:
        word = current.group("dq") or current.group("sq") or current.group("bare")
        if word not in seen:
            seen[word] = _is_credential_word(word)
        if seen[word]:
            return current.start()
        last = current
        current = _next_chain_label(text, current)
    return last.end()


def _chain_end(text: str, start: int, matched: int) -> tuple[int, int]:
    """End of the assignment whose first value spans ``start`` to ``matched``, chain included,
    and the start of its innermost value (``start`` without a chain).

    ``password: client_secret = 'v'`` (any depth, ``a: b: c = v``): while the candidate value
    is a credential label followed by ``=``/``:``, step to the value after that operator, so the
    span covers the innermost value. Each step costs at most the label it moves over (the value
    is matched once, at the end of the chain), so the walk is linear.
    """
    label = _chain_label(text, start)
    if label is None:
        return matched, start
    while (following := _next_chain_label(text, label)) is not None:
        label = following
    value = _CHAIN_VALUE.match(text, label.end())
    if value is not None:
        return max(matched, value.end("value")), value.start("value")
    inner = label.end()
    while inner < label.end() + _CHAIN_MAX_BLANKS and text[inner : inner + 1] in (" ", "\t"):
        inner += 1
    return max(matched, label.end()), inner


# --- opaque_secret -----------------------------------------------------------------------

#: A run of 40 or more key-material characters, scanned once per run (lookbehind).
_OPAQUE_RUN: Final = re.compile(r"(?<![A-Za-z0-9+/_=-])[A-Za-z0-9+/_=-]{40,}")
#: Shannon entropy per character; random base64 of 40 characters scores about 4.7.
_MIN_ENTROPY_BITS: Final = 4.0
#: Mean length of lowercase runs; random base64 is about 1.7, camelCase words and paths 4+.
_MAX_MEAN_LOWER_RUN: Final = 3.0
_LOWER_RUN: Final = re.compile(r"[a-z]+")


#: Runs whose exact shape says they are public: they are digests or image bytes, not keys.
#: Subresource integrity: the algorithm and exactly the base64 length of its digest.
_SRI: Final = re.compile(
    r"sha256-[A-Za-z0-9+/]{43}=|sha384-[A-Za-z0-9+/]{64}|sha512-[A-Za-z0-9+/]{86}=="
)
#: A hex digest glued to a label that names one (``IMAGE_SHA256=...``). Another label
#: (``NOTE=``, ``ENCRYPTION_KEY=``) stays redacted: 64 hex digits are also an AES key.
_LABELLED_DIGEST: Final = re.compile(
    r"(?:[A-Za-z0-9]{1,32}_){0,6}+(?i:sha(?:1|256|384|512)?|digest|checksum|commit)"
    r"=(?:[0-9a-f]{40}|[0-9a-f]{64}|[0-9a-f]{96}|[0-9a-f]{128})"
)
#: The base64 of each image format's signature. A ``data:`` URI without it is still redacted.
_IMAGE_SIGNATURES: Final[tuple[tuple[str, str], ...]] = (
    ("data:image/png;base64,", "iVBORw0KGg"),
    ("data:image/jpeg;base64,", "/9j/"),
    ("data:image/gif;base64,", "R0lGOD"),
    ("data:image/webp;base64,", "UklGR"),
)


def _is_public_shape(text: str, start: int, run: str) -> bool:
    if _SRI.fullmatch(run) is not None or _LABELLED_DIGEST.fullmatch(run) is not None:
        return True
    return any(
        run.startswith(signature) and text.endswith(prefix, 0, start)
        for prefix, signature in _IMAGE_SIGNATURES
    )


def _looks_like_key_material(run: str) -> bool:
    if not _mixed_case_digit(run):
        return False
    size = len(run)
    entropy = -sum((k / size) * math.log2(k / size) for k in Counter(run).values())
    if entropy < _MIN_ENTROPY_BITS:
        return False
    lowers = [len(r) for r in _LOWER_RUN.findall(run)]
    return sum(lowers) / len(lowers) < _MAX_MEAN_LOWER_RUN


class OpaqueSecretDetector(_Base):
    """Long opaque runs that look like key material (Clarification 9).

    A run of 40 or more ``[A-Za-z0-9+/_=-]`` characters is reported when it contains an
    uppercase letter, a lowercase letter and a digit, its Shannon entropy is at least 4.0 bits
    per character, and its lowercase letters average fewer than 3 per run (so camelCase
    identifiers, paths, slugs, hex digests and repeated characters do not match). Category
    ``other``, confidence ``low``, sensitivity ``credentials``, always replaced. Integrity
    hashes, labelled digests and inline images are left (``_is_public_shape``).
    """

    detector_id = "opaque_secret"
    version = _PATCHED_VERSION
    kinds = frozenset({"other"})
    _category = "other"
    _confidence = "low"
    _sensitivity = "credentials"

    def find(self, text: str) -> tuple[Match, ...]:
        return tuple(
            self._match(m.start(), m.end())
            for m in _OPAQUE_RUN.finditer(text)
            if _looks_like_key_material(m.group())
            and not _is_public_shape(text, m.start(), m.group())
        )


def secret_detectors() -> tuple[Detector, ...]:
    """One instance of each credential and secret detector, in a stable order."""
    return (
        PrivateKeyDetector(),
        JwtDetector(),
        BearerTokenDetector(),
        CloudAccessKeyDetector(),
        VendorApiKeyDetector(),
        ConnectionStringDetector(),
        UrlWithCredentialsDetector(),
        PasswordAssignmentDetector(),
        OpaqueSecretDetector(),
    )
