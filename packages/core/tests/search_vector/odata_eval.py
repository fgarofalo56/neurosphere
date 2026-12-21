"""A strict evaluator for the OData filter subset the product emits (test helper)."""

from __future__ import annotations

import re
from typing import Any

_TOKEN = re.compile(r"\s*(?:(\()|(\))|(,)|'((?:[^']|'')*)'|([A-Za-z_][A-Za-z0-9_.]*))")


def _tokenize_odata(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    pos = 0
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"unparseable filter at {pos}: {text[pos:]!r}")
        pos = m.end()
        if m.group(1):
            out.append(("(", "("))
        elif m.group(2):
            out.append((")", ")"))
        elif m.group(3):
            out.append((",", ","))
        elif m.group(4) is not None:
            out.append(("str", m.group(4).replace("''", "'")))
        else:
            out.append(("id", m.group(5)))
    return out


def evaluate_filter(text: str, doc: dict[str, Any]) -> bool:
    """A strict evaluator for the OData subset the product emits; anything else raises."""
    toks = _tokenize_odata(text)
    i = 0

    def peek() -> tuple[str, str]:
        return toks[i] if i < len(toks) else ("end", "")

    def take(kind: str, value: str | None = None) -> str:
        nonlocal i
        k, v = peek()
        if k != kind or (value is not None and v != value):
            raise ValueError(f"expected {kind} {value!r}, got {k} {v!r}")
        i += 1
        return v

    def parse_or() -> bool:
        left = parse_and()
        while peek() == ("id", "or"):
            take("id", "or")
            right = parse_and()
            left = left or right
        return left

    def parse_and() -> bool:
        left = parse_atom()
        while peek() == ("id", "and"):
            take("id", "and")
            right = parse_atom()
            left = left and right
        return left

    def parse_atom() -> bool:
        if peek()[0] == "(":
            take("(")
            value = parse_or()
            take(")")
            return value
        name = take("id")
        if name == "search.in":
            take("(")
            field = take("id")
            take(",")
            values = take("str")
            take(",")
            delim = take("str")
            take(")")
            return doc.get(field) in values.split(delim)
        take("id", "eq")
        return doc.get(name) == take("str")

    result = parse_or()
    if i != len(toks):
        raise ValueError(f"trailing tokens: {toks[i:]}")
    return result
