# ruff: noqa: S311 - seeded, reproducible synthetic data, not cryptography
"""PRP-111 item 1c: a labelled credential of any length is spanned whole.

Values are built at runtime and never appear in an assertion message: a failure names the label
form, the alphabet and the length only.
"""

from __future__ import annotations

import json
import random
import string
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

import pytest
from neurosphere_core.classification import (
    Match,
    Redacted,
    RedactionBudget,
    RedactionConfig,
    default_detector_set,
    placeholder,
    redact,
)
from neurosphere_core.classification.detectors.secret_detectors import (
    PasswordAssignmentDetector,
    VendorApiKeyDetector,
)

from .frozen_v1_0_0 import assignment_spans_v1_0_0, key_context_spans_v1_0_0

ASSIGNMENT: Final = PasswordAssignmentDetector()
VENDOR: Final = VendorApiKeyDetector()
SET: Final = default_detector_set()
CONFIG: Final = RedactionConfig()
#: Sweeps check coverage, not speed; the growth tests below check speed.
BUDGET: Final = RedactionBudget(max_seconds=60.0)

# Labels are split so that no assignment-shaped literal is in this file.
_PW: Final = "pass" + "word"
_TOKEN: Final = "to" + "ken"
_SECRET: Final = "client_" + "secret"
_API: Final = "api" + "-key"
_SUB: Final = "subscription" + "-key"
_MARK: Final = "<value>"
_BS: Final = chr(92)
_DQ: Final = '"'


def _redacted(text: str) -> str:
    result = redact(text, part="prompt", config=CONFIG, detector_set=SET, budget=BUDGET)
    assert isinstance(result, Redacted), "redaction failed"
    return result.text


# --- no residue at any length --------------------------------------------------------------


@dataclass(frozen=True)
class _Form:
    """``template`` holds the mark; ``encode`` writes a value as it appears between quotes."""

    template: str
    encode: Callable[[str], str] = str
    quoted: bool = False
    #: The value class of the header and query context is letters, digits and ``%+/=_-``.
    key_class: bool = False
    #: JSON inside a JSON string: an escaped quote in a value within the bound ends the span.
    nested: bool = False


def _json1(value: str) -> str:
    return json.dumps(value)[1:-1]


def _json2(value: str) -> str:
    return _json1(_json1(value))


def _json3(value: str) -> str:
    return _json1(_json2(value))


def _doubled(value: str) -> str:
    return value.replace("'", "''").replace(_BS, "/")


_BODY: Final = '{"' + _PW + '": "' + _MARK + '", "n": 1}'

FORMS: Final[dict[str, _Form]] = {
    "equals": _Form(f"{_TOKEN}={_MARK}"),
    "colon": _Form(f"{_PW}: {_MARK}"),
    "is": _Form(f"{_PW} is {_MARK}"),
    "flag": _Form(f"run --client-{_SECRET[7:]} {_MARK}"),
    "flag-powershell": _Form(f"Connect-Thing -{_PW.title()} {_MARK}"),
    "chain": _Form(f"{_PW}: {_SECRET} = {_MARK}"),
    "key-header": _Form(f"{_API}: {_MARK}"),
    "key-query": _Form(f"https://h.example/a?{_SUB}={_MARK}", key_class=True),
    "key-quoted": _Form(f'"{_SUB}": "{_MARK}"', key_class=True),
    "double-quoted": _Form(f'{_TOKEN} = "{_MARK}"', _json1, quoted=True),
    "single-quoted": _Form(f"{_SECRET}='{_MARK}'", _doubled, quoted=True),
    "json": _Form('{"' + _TOKEN + '": "' + _MARK + '", "n": 1}', _json1, quoted=True),
    "flag-quoted": _Form(f'run --{_PW} "{_MARK}" --verbose', _json1, quoted=True),
    "chain-quoted": _Form(f"{_PW}: {_SECRET} = '{_MARK}'", _doubled, quoted=True),
    "json-in-json": _Form(json.dumps({"arguments": _BODY}), _json2, quoted=True, nested=True),
    "json-in-json-in-json": _Form(
        json.dumps({"a": json.dumps({"b": _BODY})}), _json3, quoted=True, nested=True
    ),
    "flag-escaped": _Form(
        json.dumps({"cmd": f'run --{_PW} "{_MARK}" --verbose'}), _json2, quoted=True, nested=True
    ),
    "chain-escaped": _Form(
        json.dumps({"cmd": f'{_PW}: {_SECRET} = "{_MARK}"'}), _json2, quoted=True, nested=True
    ),
}

_SYMBOLS: Final = string.ascii_letters + string.digits + "!#$%&*+,-./:;<=>?@^_`|~(){}[]"
_KEY_CLASS: Final = string.ascii_letters + string.digits + "%+/=_-"
#: The detectors' own head bound: values up to this length behave exactly as in 1.0.0.
_HEAD: Final = 512


def _run(rng: random.Random, alphabet: str, size: int) -> str:
    return rng.choice("bcdf") + "".join(rng.choices(alphabet, k=size - 1))


def _words(rng: random.Random, size: int) -> str:
    out = ""
    while len(out) < size:
        out += "".join(rng.choices(string.ascii_lowercase, k=rng.randint(2, 9))) + " "
    return out[: size - 1] + "z"


def _values(form: _Form, rng: random.Random, size: int) -> dict[str, str]:
    values = {
        "hex": _run(rng, "0123456789abcdef", size),
        "alphanumeric": _run(rng, string.ascii_letters + string.digits, size),
        "low-entropy": _run(rng, "01", size),
        "symbols": _run(rng, _KEY_CLASS if form.key_class else _SYMBOLS, size),
    }
    if form.quoted:
        values["words"] = _words(rng, size)
        if not form.nested or size > _HEAD:
            values["quotes"] = _run(rng, _SYMBOLS + " " + _DQ * 4 + "'" * 4 + _BS * 4, size)
    return values


def _check(condition: bool, tag: object) -> None:
    """Fail with ``tag`` only: a plain ``assert`` would print the compared texts."""
    if not condition:
        pytest.fail(str(tag), pytrace=False)


def _residue(output: str, encoded: str, template: str) -> int:
    """8-character windows of the encoded value in ``output`` that the template does not hold."""
    windows = {output[i : i + 8] for i in range(len(output) - 7)}
    return sum(w in encoded and w not in template for w in windows)


@pytest.mark.parametrize("name", sorted(FORMS))
@pytest.mark.parametrize(
    "sizes",
    [range(1, 65), range(500, 701), (1400, 5000, 100_000)],
    ids=["1-64", "500-700", "long"],
)
def test_no_residue_and_text_around_is_kept(name: str, sizes: range | tuple[int, ...]) -> None:
    form = FORMS[name]
    before, after = form.template.split(_MARK)
    for size in sizes:
        rng = random.Random(f"whole:{name}:{size}")
        for alphabet, value in _values(form, rng, size).items():
            encoded = form.encode(value)
            output = _redacted(f"first line\nintro {before}{encoded}{after} outro\nlast line")
            tag = f"{name}/{alphabet}/{size}"
            if size < 16 and form.key_class:
                continue  # below the shortest value the rule accepts
            _check(_residue(output, encoded, form.template) == 0, tag)
            _check(output.startswith("first line\nintro "), tag)
            _check(output.endswith(" outro\nlast line"), tag)
            _check(output.count("[[ns-redacted:") == 1, tag)
            _check(_redacted(output) == output, tag)


@pytest.mark.parametrize("size", [540, 1400, 100_000])
def test_the_other_json_fields_are_kept(size: int) -> None:
    value = _words(random.Random(size), size)
    document = {"user": "someone", _PW: value, "note": "kept text"}
    for text, quote in ((json.dumps(document), '"'), (json.dumps(json.dumps(document)), _BS + '"')):
        output = _redacted(text)
        _check(
            f"{quote}user{quote}: {quote}someone{quote}" in output, "text around the value changed"
        )
        _check(
            f"{quote}note{quote}: {quote}kept text{quote}" in output,
            "text around the value changed",
        )


# --- values that start with punctuation ------------------------------------------------------

_STARTS: Final = ("{", "[", "(", "<", "-", "=", "7", _BS)
#: The rules never read these as the start of a value without quotes, whatever the length: a
#: bare value (a brace or bracket opens a structure) and a flag value (also ``=`` and ``:``).
_NOT_BARE: Final = frozenset("{[")
_NOT_FLAG: Final = frozenset("{[=")
_CHAIN_WORDS: Final = (_TOKEN, _SECRET, "api" + "_key")


def _chains() -> dict[str, tuple[_Form, frozenset[str]]]:
    """Chains of 1 to 3 labels after the first one, with and without blanks."""
    none = frozenset[str]()
    out: dict[str, tuple[_Form, frozenset[str]]] = {}
    for depth in (1, 2, 3):
        words = _CHAIN_WORDS[:depth]
        glued = f"{_PW}:" + ":".join(words) + "="
        spaced = f"{_PW}: " + ": ".join(words) + " = "
        flag = f"run --{_PW} " + "=".join(words) + "="
        in_json = json.dumps({"cmd": f"{glued}{_MARK} x"})
        escaped = json.dumps({"cmd": f'{glued}"{_MARK}"'})
        forms = {
            "glued": (_Form(glued + _MARK), none),
            "equals": (_Form(glued.replace(":", "=") + _MARK), none),
            "after-count": (_Form(f"{_TOKEN}_count:{glued}{_MARK}"), none),
            "blanks": (_Form(spaced + _MARK), _NOT_BARE),
            "flag": (_Form(flag + _MARK), none),
            "in-json": (_Form(in_json, _json1), none),
            "quoted": (_Form(f'{glued}"{_MARK}"', _json1, quoted=True), none),
            "blanks-quoted": (_Form(f"{spaced}'{_MARK}'", _doubled, quoted=True), none),
            "escaped": (_Form(escaped, _json2, quoted=True, nested=True), none),
        }
        out |= {f"chain-{depth}-{name}": entry for name, entry in forms.items()}
    return out


def _start_forms() -> dict[str, tuple[_Form, frozenset[str]]]:
    """Every form with the first characters its rule does not read as a value."""
    out = _chains()
    for name, form in FORMS.items():
        if form.key_class:
            refused = frozenset(_STARTS) - frozenset(_KEY_CLASS)
        elif form.quoted:
            refused = frozenset[str]()
        else:
            refused = _NOT_FLAG if name.startswith("flag") else _NOT_BARE
        out[name] = (form, refused)
    return out


START_FORMS: Final = _start_forms()


def _reach(text: str, start: int, *, key_context: bool) -> int:
    """End of the spans that cover ``text`` from ``start`` on without a gap."""
    reach = start
    found = ASSIGNMENT.find(text) + (VENDOR.find(text) if key_context else ())
    for span_start, span_end in sorted(_spans(found)):
        if span_start <= reach:
            reach = max(reach, span_end)
    return reach


@pytest.mark.parametrize("name", sorted(START_FORMS))
def test_any_first_character_is_covered_at_any_length(name: str) -> None:
    form, refused = START_FORMS[name]
    before, after = form.template.split(_MARK)
    # At most the closing quote, with its backslashes, goes with the value.
    closing = len(after) - len(after.lstrip(_BS + _DQ + "'")) if form.quoted else 0
    both = ("0123456789abcdef", _KEY_CLASS if form.key_class else _SYMBOLS)
    for size in (64, 505, 512, 513, 600, 1400, 100_000):
        rng = random.Random(f"start:{name}:{size}")
        for index, first in enumerate(_STARTS):
            for alphabet in both if size < 100_000 else both[index % 2 :][:1]:  # for speed
                encoded = form.encode(first + _run(rng, alphabet, size - 1))
                start, end = len(before), len(before) + len(encoded)
                if name == "equals" and first == "=":
                    start += 1  # ``==`` is the operator
                text = f"{before}{encoded}{after} outro"
                reach = _reach(text, start, key_context=name.startswith("key"))
                tag = f"{name}/start {index}/{len(alphabet)} characters/{size}"
                if first in refused:
                    _check(reach == start, f"{tag}: now read as a value")
                    continue
                _check(reach >= end, f"{tag}: {end - reach} characters left")
                _check(reach <= end + closing, f"{tag}: text after the value was taken")


@pytest.mark.parametrize("depth", [1, 2, 3, 200])
def test_text_after_a_short_chained_value_is_kept(depth: int) -> None:
    """Also when the labels alone are longer than the bound."""
    chain = f"{_PW}:" + f"{_TOKEN}:" * depth
    kept = f"{_PW}:{placeholder('password_assignment')}"
    long_text = "a" * 900
    for value in ('"abc"', "'abc'", "{abc}", "abc"):
        for tail in (" " + long_text, f' "{long_text}"'):
            _check(_redacted(chain + value + tail) == kept + tail, f"{depth}/{value[0]}")
    glued = "," + long_text
    _check(_redacted(f'{chain}"abc"{glued}') == kept + glued, f"{depth}/glued")


def test_text_after_a_quoted_value_that_starts_like_a_chain_is_kept() -> None:
    for size in (490, *range(495, 520), 600, 5000):
        for quote in ('"', "'"):
            value = f"{quote}{_TOKEN}{_BS}{quote}={{" + "a" * size + quote
            output = _redacted(f"{_PW}={value},kept,text")
            _check(
                output == f"{_PW}={placeholder('password_assignment')},kept,text",
                f"{size}/{'double' if quote == _DQ else 'single'}",
            )


def test_exempt_values_stay_exempt_whatever_follows() -> None:
    for tail in ("", " " + _words(random.Random(9), 900)):
        for index, value in enumerate(("null", "true", "123456", placeholder("jwt"))):
            _check(ASSIGNMENT.find(f"{_TOKEN}={value}{tail}") == (), index)


_DASHES: Final = "-" * 5
#: Formats whose rules have no length bound: text before the value, then text after it.
_UNBOUNDED: Final[dict[str, tuple[str, str]]] = {
    "bearer": ("Bear" + "er ", ""),
    "jwt": ("ey" + "Jhbgc.ey" + "Jzdw.", ""),
    "github": ("gh" + "p_", ""),
    "sk": ("s" + "k-A1", ""),
    "slack": ("xo" + "xb-", ""),
    "connection-string": ("Endpoint=sb://h.example/;SharedAccess" + "Key=", ""),
    "sas": ("https://h.example/c?sv=1&si" + "g=", "&se=1"),
    "url-userinfo": ("postgres://user" + ":", "@h.example/db"),
    "private-key": (
        f"{_DASHES}BEGIN PRIVATE" + f" KEY{_DASHES}\n",
        f"\n{_DASHES}END PRIVATE KEY{_DASHES}",
    ),
}


@pytest.mark.parametrize("name", sorted(_UNBOUNDED))
def test_other_credential_rules_have_no_length_bound(name: str) -> None:
    before, after = _UNBOUNDED[name]
    for size in (500, 513, 700, 2049, 5000, 100_000):
        value = _run(random.Random(f"{name}:{size}"), "0123456789abcdef", size)
        output = _redacted(f"intro {before}{value}{after} outro")
        _check(_residue(output, value, "") == 0, f"{name}/{size}")
        _check(output.startswith("intro ") and output.endswith(" outro"), f"{name}/{size}")


# --- values without a closing quote --------------------------------------------------------


@pytest.mark.parametrize(
    "opening", ['"', "'", _BS + '"', _BS * 3 + "'"], ids=["d", "s", "ed", "es"]
)
@pytest.mark.parametrize("end", ["", "\n", "\r\n"], ids=["eof", "lf", "crlf"])
def test_unclosed_long_value_is_covered_to_the_end_of_the_line(opening: str, end: str) -> None:
    for size in (513, 700, 5000, 100_000):
        for value in (
            _run(random.Random(size), "0123456789abcdef", size),
            _words(random.Random(size), size),
        ):
            tail = f"{end}next line" if end else ""
            output = _redacted(f"intro {_PW}={opening}{value}{tail}")
            _check(output == f"intro {_PW}={placeholder('password_assignment')}{tail}", size)


def test_truncated_tool_arguments_stop_at_the_outer_string() -> None:
    """The inner string is cut short, so the outer closing quote ends the value."""
    value = _words(random.Random(5), 900)
    text = json.dumps({"arguments": '{"' + _PW + '": "' + value, "model": "kept"})
    output = _redacted(text)
    _check(_residue(output, value, "") == 0, "residue")
    _check(output.endswith('", "model": "kept"}'), "text around the value changed")


def test_quote_after_a_backslash_still_closes_a_short_value() -> None:
    """A Windows path in quotes: the long text after it on the line is not part of it."""
    tail = " then " + _words(random.Random(6), 900)
    for quote in ('"', "'"):
        text = f"{_PW}={quote}C:{_BS}dir{_BS}{quote}{tail}"
        _check(_redacted(text).endswith(tail), "text around the value changed")
        # The same quote before more value characters closes nothing.
        inside = f"{_PW}={quote}abc{_BS}{quote}x{tail}"
        _check(
            _redacted(inside) == f"{_PW}={placeholder('password_assignment')}",
            "text around the value changed",
        )


def test_empty_and_exempt_values_stay_exempt_before_long_text() -> None:
    tail = _words(random.Random(8), 900)
    texts = [
        '{"' + _PW + '": "", "note": "' + tail + '"}',
        f"{_PW}='' " + tail,
        f'{_TOKEN}_count="{tail}"',
        f'--{_TOKEN}-count "{tail}"',
        f'{_PW}="{placeholder("jwt")} {tail}"',
    ]
    for index, text in enumerate(texts):
        _check(ASSIGNMENT.find(text) == (), index)


# --- never less than version 1.0.0 ---------------------------------------------------------

_FRAGMENTS: Final = (
    _PW, _TOKEN, _SECRET, "pwd", "api" + "_key", _API, _SUB, f"{_TOKEN}_count", "label",
    "--" + _PW, f"-{_PW.title()}", "--x", '"' + _PW + '"', "'" + _TOKEN + "'",
    _BS + '"' + _PW + _BS + '"', " is ", "=", ":", ": ", " = ", "=>", "->", ":=", "==", " ", "  ",
    "\n", "\r\n", "\t", '"', "'", '""', "''", _BS, _BS * 2, _BS + '"', _BS + "'", _BS * 3 + '"',
    _BS * 5 + '"', _BS * 7 + '"', ",", ";", "{", "}", "[", "]", "null", "123456",
    "x", "-", "%", "Ab1",
)  # fmt: skip
_PLACEHOLDERS: Final = (placeholder("jwt"), placeholder("password_assignment"))


def _random_text(rng: random.Random, *, long: bool) -> str:
    parts: list[str] = []
    for _ in range(rng.randint(3, 24)):
        pick = rng.random()
        if pick < 0.72:
            parts.append(rng.choice(_FRAGMENTS))
        elif pick < 0.76:
            parts.append(rng.choice(_PLACEHOLDERS))
        elif not long:
            parts.append("".join(rng.choices("abc 01", k=rng.randint(1, 12))))
        else:
            size = rng.choice((8, 40, 300, 480, 505, 510, 511, 512, 513, 520, 700, 1100))
            parts.append("".join(rng.choices(rng.choice(("0af", "ab ", "x=y", "a" + _BS)), k=size)))
    return "".join(parts)


def _cells(spans: list[tuple[int, int]]) -> set[int]:
    return {i for start, end in spans for i in range(start, end)}


def _spans(found: tuple[Match, ...]) -> list[tuple[int, int]]:
    return [(m.start, m.end) for m in found]


@pytest.mark.parametrize("block", range(8))
def test_covers_everything_the_old_rules_covered(block: int) -> None:
    more = 0
    for case in range(800):
        text = _random_text(random.Random(f"superset:{block}:{case}"), long=True)
        for old, new in (
            (assignment_spans_v1_0_0(text), _spans(ASSIGNMENT.find(text))),
            (key_context_spans_v1_0_0(text), _spans(VENDOR.find(text))),
        ):
            old_cells, new_cells = _cells(old), _cells(new)
            assert old_cells <= new_cells, f"block {block} case {case}"
            more += len(new_cells) > len(old_cells)
    assert more > 50, "the corpus holds too few long values to mean anything"


def test_values_within_the_bound_keep_their_exact_spans() -> None:
    """Except a value in escaped quotes, which now runs to its own closing quote (issue 409)."""
    longer = 0
    for case in range(8000):
        text = _random_text(random.Random(f"same:{case}"), long=False)
        if max(map(len, text.splitlines()), default=0) > _HEAD:
            continue
        old, new = assignment_spans_v1_0_0(text), _spans(ASSIGNMENT.find(text))
        if _BS + '"' in text or _BS + "'" in text:
            _check(_cells(old) <= _cells(new), case)
            longer += old != new
        else:
            _check(new == old, case)
        _check(_spans(VENDOR.find(text)) == key_context_spans_v1_0_0(text), case)
    assert 0 < longer < 400, longer


@pytest.mark.parametrize("size", [1, 8, 40, 400, 510, 511, 512])
def test_labelled_values_up_to_the_bound_are_unchanged(size: int) -> None:
    for name, form in FORMS.items():
        values = _values(form, random.Random(f"bound:{name}:{size}"), size)
        for alphabet, value in values.items():
            if alphabet == "quotes":
                continue  # encoded escapes make it longer than the bound
            # A long line alone must not change a short value either.
            for tail in ("", " " + _words(random.Random(size), 900)):
                text = form.template.replace(_MARK, value) + tail
                tag = f"{name}/{alphabet}/{size}"
                found = ASSIGNMENT.find(text)
                _check(_spans(found) == assignment_spans_v1_0_0(text), tag)
                assert all(m.confidence == "medium" for m in found), tag
                old = key_context_spans_v1_0_0(text)
                new = [m for m in VENDOR.find(text) if m.confidence == "high"]
                _check(_spans(tuple(new)) == old, tag)


def test_redaction_of_random_texts_is_idempotent_and_keeps_placeholders_whole() -> None:
    for case in range(1000):
        text = _random_text(random.Random(f"idem:{case}"), long=True)
        output = _redacted(text)
        _check(_redacted(output) == output, case)
        for found in (ASSIGNMENT.find(text), VENDOR.find(text)):
            for token in _PLACEHOLDERS:
                at = text.find(token)
                while at >= 0:
                    inside = at + len(token)
                    assert not any(
                        at < edge < inside for m in found for edge in (m.start, m.end)
                    ), case
                    at = text.find(token, inside)


# --- linear time ---------------------------------------------------------------------------


def _levels(quote: str) -> str:
    return "".join(f"pwd={_BS * level}{quote}" for level in range(1, 9))


_FILL: Final = "a" * 600
#: Unit repeated to the wanted size, and a prefix written once.
_GROWTH: Final[dict[str, tuple[str, str]]] = {
    "unclosed-double": ("", _PW + '="'),
    "unclosed-single-blank": ("", _PW + "= '"),
    "alternating-openings": ("", _PW + '="' + _PW + "='"),
    "alternating-quotes": (_PW + "=", "\"'"),
    "double-quote-run": (_PW + "=", '"'),
    "doubled-then-label": ("", _PW + '=""""'),
    "odd-quotes-then-label": ("", _PW + '="""'),
    "escaped-quotes": (_PW + '="', _BS + '"'),
    "escaped-quote-then-label": ("", _PW + '="' + _BS + '"'),
    "backslash-run": (_PW + '="', _BS),
    "backslash-run-escaped": (_PW + "=" + _BS + '"', _BS),
    "backslash-bare": (_PW + "=", _BS),
    "levels-then-deep-quotes": (_levels('"') + _levels("'"), _BS * 15 + '"' + _BS * 15 + "'"),
    "levels-then-fill": (_levels('"') + _levels("'"), "a"),
    "levels-repeated": ("", _levels('"') + _levels("'")),
    "label-characters": (_PW + '="', "a_b-"),
    "label-characters-bare": (_PW + "=", "a_b-"),
    "labels-in-long-bare-value": (_PW + "=", _PW + "=" + _FILL),
    "labels-in-long-quoted-value": (_PW + "='", _PW + '="' + _FILL),
    "long-quoted-values": ("", _PW + '="' + _FILL + '" '),
    "long-unclosed-lines": ("", _PW + '="' + _FILL + "\n"),
    "rejected-unclosed": ("", _TOKEN + '_count="'),
    "flags-unclosed": ("", "--" + _PW + ' "'),
    "flags-alternating": ("", "--" + _PW + ' "--' + _PW + " '"),
    "chains-unclosed": ("", _PW + ": " + _SECRET + ' = "'),
    "chain-then-long-quote": (_PW + ": " + _SECRET + ' = "', "a "),
    "chain-then-brace": (_PW + ":" + _TOKEN + "={", "a"),
    "chains-with-braces": ("", _PW + ":" + _TOKEN + "={" + _FILL),
    "chain-in-quotes": ("", _PW + '="' + _TOKEN + _BS + '"={' + _FILL),
    "chain-in-escaped-quotes": ("", _PW + "=" + _BS + '"' + _TOKEN + _BS * 3 + '"={' + _FILL),
    "chains-then-blank-brace": ("", _PW + ":" + (_TOKEN + ":") * 100 + " {" + _FILL + " "),
    "key-labels-in-one-run": ("", _API + "=" + _FILL + "="),
    "key-run": (_API + "=", "a"),
}


def _best_time(detector: PasswordAssignmentDetector | VendorApiKeyDetector, text: str) -> float:
    best = float("inf")
    for _ in range(3):
        started = time.perf_counter()
        detector.find(text)
        best = min(best, time.perf_counter() - started)
    return best


@pytest.mark.parametrize("name", sorted(_GROWTH))
def test_time_grows_linearly(name: str) -> None:
    prefix, unit = _GROWTH[name]
    small, large = (prefix + unit * (size // len(unit)) for size in (250_000, 1_000_000))
    for detector in (ASSIGNMENT, VENDOR):
        first, second = _best_time(detector, small), _best_time(detector, large)
        # Four times the text: about 4 when linear, 16 when quadratic. The constant absorbs
        # timer noise on inputs that take a few milliseconds.
        assert second < 9 * first + 0.05, f"{detector.detector_id}: {first:.3f}s -> {second:.3f}s"
