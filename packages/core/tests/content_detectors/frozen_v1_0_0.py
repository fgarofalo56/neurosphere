"""The labelled-value rules of detector version 1.0.0, frozen for comparison tests only.

``test_whole_values.py`` checks that the shipped detectors cover every character these rules
cover. Never edit or import this outside that test: it is a copy, so a later change to the
package cannot move the baseline.
"""

from __future__ import annotations

import re
from typing import Final

__all__ = ["assignment_spans_v1_0_0", "key_context_spans_v1_0_0"]

_PLACEHOLDER_START: Final = "[[ns-redacted:"
_KEY_CONTEXT: Final = re.compile(
    r"(?i)(?:ocp-apim-subscription-key|subscription-key|api-key)[\"']?[ \t]{0,4}[:=]"
    r"[ \t]{0,4}[\"']?(?P<value>[A-Za-z0-9%+/=_-]{16,512})"
)


def key_context_spans_v1_0_0(text: str) -> list[tuple[int, int]]:
    return [m.span("value") for m in _KEY_CONTEXT.finditer(text)]


_KW_PATTERN: Final = (
    r"password|passwd|passphrase|passcode|pwd|\bpin|secret|token"
    r"|api[_-]?key|apikey|access[_-]?key|private[_-]?key"
)
#: A value: a quoted string (backslash escapes and doubled quotes stay inside it, so
#: ``"two \"quoted\" words"`` and ``'it''s'`` are spanned whole; a plain quoted run is the
#: fallback for a trailing backslash) or an unquoted run. Each repeated item is a single
#: character or a fixed two-character pair, so the bounded repetition never nests.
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
    rf"(?P<value>{_ESCAPED_QUOTED}|{_VALUE_PATTERN})"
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
    rf"(?P<value>{_ESCAPED_QUOTED}"
    r"|\"(?:[^\"\\\r\n]|\\[^\r\n]|\"\"){1,512}\"|'(?:[^'\\\r\n]|\\[^\r\n]|''){1,512}'"
    r"|\"[^\"\r\n]{1,512}\"|'[^'\r\n]{1,512}'|(?:[^\s\"'{\[=:-]|-(?![-\s]))[^\s\"']{0,511})"
)
_CHAIN_VALUE: Final = re.compile(rf"[ \t]{{0,4}}(?P<value>{_ESCAPED_QUOTED}|{_VALUE_PATTERN})")
_CHAIN_MAX_BLANKS: Final = 4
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


def assignment_spans_v1_0_0(text: str) -> list[tuple[int, int]]:
    spans = _assignment_spans(text)
    flags = _flag_spans(text)
    if not flags:  # assignment spans are already ordered and disjoint
        return spans
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans + flags):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _assignment_spans(text: str) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    pos = 0
    while True:
        m = _ASSIGNMENT.search(text, pos)
        if m is None:
            break
        if _accepted(text, m):
            end = max(m.end("value"), _chain_end(text, m.start("value")))
            out.append((m.start("value"), end))
            pos = end
        elif (label := _chain_label(text, m.start("value"))) is not None:
            # The outer label is not a credential, but its "value" is a label: rescan from
            # the first credential label in the chain so it is judged on its own.
            pos = _first_credential_label(text, label)
        else:
            pos = m.end()
    return out


def _flag_spans(text: str) -> list[tuple[int, int]]:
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
        if seen[flag] and _value_accepted(m.group("value"), is_token=token):
            out.append((m.start("value"), m.end("value")))
            pos = m.end("value")
        else:
            pos = m.start("value")  # the rejected value may hold the next flag
    return out


def _accepted(text: str, m: re.Match[str]) -> bool:
    kw = m.group("kw").lower()
    if "is" in m.group("sep").lower() and kw not in _IS_ALLOWED:
        return False
    if _is_metadata_label(text, m.start("kw"), kw, m.group("suffix")):
        return False
    return _value_accepted(m.group("value"), is_token=kw == "token")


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


def _chain_end(text: str, start: int) -> int:
    """End of a chained assignment whose first value starts at ``start``, else ``start``.

    ``password: client_secret = 'v'`` (any depth, ``a: b: c = v``): while the candidate value
    is a credential label followed by ``=``/``:``, step to the value after that operator, so the
    span covers the innermost value. Each step costs at most the label it moves over (the value
    is matched once, at the end of the chain), so the walk is linear.
    """
    label = _chain_label(text, start)
    if label is None:
        return start
    while (following := _next_chain_label(text, label)) is not None:
        label = following
    value = _CHAIN_VALUE.match(text, label.end())
    return label.end() if value is None else value.end("value")
