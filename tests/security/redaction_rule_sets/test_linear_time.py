"""Issues 389 and 411: every credential pattern is linear on hostile input.

Each text is built to make the old spelling of a pattern retry every suffix of a long run. The
bound is generous for a shared CI runner and still far below what the old patterns needed at the
same size (the pull request has the before and after table). The growth test is the real check:
eight times the text may not cost anywhere near the 64 times a quadratic pattern costs.

The rewritten contract patterns must also accept and refuse exactly the same texts as before.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

import pytest
from neurosphere_api.copilot.redaction import redact_for_storage
from neurosphere_core.audit.content_guard import find_sensitive_content
from neurosphere_core.audit.siem import to_siem_signal
from neurosphere_core.classification import text_rules
from neurosphere_core.copilot.models import redact_text as copilot_redact
from neurosphere_core.evaluation.safety import models as safety_models
from neurosphere_core.interactions.store import validate_redacted_content
from neurosphere_core.observability import redact_text as log_redact

from .rule_set_corpus import random_texts, samples

SIZE: Final = 200_000
#: Seconds for ``SIZE`` characters. The old copilot rules needed about 40 minutes for "a-".
BOUND: Final = 3.0
_ROOT: Final = Path(__file__).resolve().parents[3]


def _validators() -> Any:
    name = "ns_issue411_validators"
    if name not in sys.modules:
        directory = str(_ROOT / "tests" / "contracts")
        spec = importlib.util.spec_from_file_location(name, f"{directory}/validators.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.path.insert(0, directory)
        try:
            sys.modules[name] = module
            spec.loader.exec_module(module)
        finally:
            sys.path.remove(directory)
    return sys.modules[name]


CONTRACT: Final[dict[str, str]] = _validators().SECRET_TEXT_PATTERNS

#: Unit repeated to the wanted size after a prefix written once.
HOSTILE: Final[dict[str, tuple[str, str]]] = {
    "one letter": ("", "a"),
    "one digit": ("", "1"),
    "jwt headers without a payload": ("", "eyJ"),
    "jwt headers in short segments": ("", "eyJaaaa."),
    "jwt header at the end of each segment": ("", "aaaaaaeyJa."),
    "hyphenated run": ("", "a-"),
    "dotted run": ("", "a."),
    "secret words in one name": ("", "tok" + "en_"),
    "secret words with boundaries": ("", "tok" + "en-"),
    "secret words then a count": ("", "sec" + "ret.count."),
    "label then blanks": ("pass" + "word", " "),
    "labels and blanks": ("", "pin   "),
    "unclosed quotes": ("", "sec" + 'ret="'),
    "alternating quotes": ("", "sec" + "ret=\"pin='"),
    "assignments": ("", "tok" + "en="),
    "addresses without a domain": ("", "a@"),
    "address with many labels": ("a@", "b."),
    "schemes without a host": ("", "a://b:"),
    "scheme characters": ("", "a+1."),
    "scheme digits": ("", "1+"),
    "key prefixes": ("", "sk-"),
    "key prefix then hyphens": ("sk", "-"),
    "private key headers": ("", "-----BEGIN "),
    "private key blocks": ("", "-----BEGIN PRIVATE" + " KEY-----"),
    "house numbers": ("", "1 a "),
    "house number then a word": ("1 ", "a"),
    "bearer words": ("", "bearer "),
    "bearer then blanks": ("bearer", " "),
    "headers with open quotes": ("", 'authorization:"'),
    "canonical ids": ("", "commercial:a:a:"),
    "docs addresses": ("", "https://docs.example.test/n/a"),
    "docs address without an end": ("https://docs.example.test/n/", "a/"),
}
DOCS: Final = "https://docs.example.test/n/"


def _siem(text: str) -> object:
    return to_siem_signal("test", {"note": text})


def _guard(text: str) -> object:
    return find_sensitive_content({"note": text})


def _contract(text: str) -> object:
    return [re.search(pattern, text) for pattern in CONTRACT.values()]


def _safety(text: str) -> object:
    return [pattern.search(text) for pattern in safety_models._SECRET_SHAPES]  # pyright: ignore[reportPrivateUsage]


TARGETS: Final[dict[str, Callable[[str], object]]] = {
    "copilot": lambda t: copilot_redact(t, docs_base_url=DOCS),
    "log": log_redact,
    "siem": _siem,
    "audit": _guard,
    "store": lambda t: redact_for_storage(t, key=None, max_chars=1000),
    "contract": _contract,
    "safety": _safety,
}


def _text(name: str, size: int) -> str:
    prefix, unit = HOSTILE[name]
    return prefix + unit * (size // len(unit))


def _best(run: Callable[[str], object], text: str, rounds: int = 3) -> float:
    best = float("inf")
    for _ in range(rounds):
        started = time.perf_counter()
        run(text)
        best = min(best, time.perf_counter() - started)
    return best


@pytest.mark.parametrize("target", sorted(TARGETS))
def test_hostile_text_stays_under_the_bound(target: str) -> None:
    run = TARGETS[target]
    for name in HOSTILE:
        elapsed = _best(run, _text(name, SIZE), rounds=1)
        assert elapsed < BOUND, f"{target}: {elapsed:.2f} s on {name}"


@pytest.mark.parametrize("target", sorted(TARGETS))
def test_time_does_not_grow_quadratically(target: str) -> None:
    run = TARGETS[target]
    for name in HOSTILE:
        small, large = _best(run, _text(name, 12_500)), _best(run, _text(name, 100_000))
        # About 8 when linear, 64 when quadratic; the constant absorbs timer noise.
        assert large < 24 * small + 0.05, f"{target}: {small:.4f} s to {large:.4f} s on {name}"


def test_storing_the_largest_hostile_content_is_fast() -> None:
    """The write path validates five parts of 32,768 characters before it encrypts them."""
    kinds = ("prompt", "response", "tool_input", "tool_output", "system_instructions")
    parts = [{"part": k, "text": "ok", "truncated": False, "findings": []} for k in kinds]
    doc = {
        "schema_version": "1.0.0",
        "interaction_id": "7f0c1d2e-3a4b-4c5d-8e6f-708192a3b4c5",
        "redaction_state": "not_required",
        "detector_set_version": "ns-detectors-1.0.0",
        "parts": parts,
    }
    validate_redacted_content(doc)  # short texts first: the document itself is valid
    for part, unit in zip(parts, ("a", "eyJ", "a+1.", "b.", "1"), strict=True):
        part["text"] = (unit * 32768)[:32768]
    started = time.perf_counter()
    validate_redacted_content(doc)
    assert time.perf_counter() - started < 1.0


# --- the rewritten contract patterns are the same rules ----------------------------------------

_JWT_BEFORE: Final = re.compile(r"eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*")
_URL_BEFORE: Final = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s/@:]+:[^\s/@]+@")


def test_rewritten_contract_patterns_decide_as_before() -> None:
    jwt, url = re.compile(CONTRACT["JWT"]), re.compile(CONTRACT["URL with userinfo"])
    refused = {"jwt": 0, "url": 0}
    texts = [s.text for s in samples()] + list(random_texts(12_000, "contract"))
    texts += [
        before + "eyJ" + "a" * head + "." + "b" * body + after
        for before in ("", "x", ".", "a.", "-", "é", "eyJ", "eyJa.")
        for head in (0, 3, 4, 5)
        for body in (0, 3, 4, 5)
        for after in ("", ".", ".c", " ", "!")
    ]
    texts += [
        before + scheme + "://" + user + ":" + "p" + end
        for before in ("", " ", "é", "1", "+", "a", "_")
        for scheme in ("", "a", "1", "1a", "a1", "1" * 40, "a" + "1" * 40, "a" * 60, "+a", "-.")
        for user in ("", "u", "u@v", "u/v")
        for end in ("@h", "h", "/@h", "@")
    ]
    for index, text in enumerate(texts):
        assert bool(jwt.search(text)) == bool(_JWT_BEFORE.search(text)), index
        assert bool(url.search(text)) == bool(_URL_BEFORE.search(text)), index
        refused["jwt"] += bool(jwt.search(text))
        refused["url"] += bool(url.search(text))
    assert min(refused.values()) > 50, refused


def test_the_safety_record_mirror_equals_the_contract_patterns() -> None:
    shapes = safety_models._SECRET_SHAPES  # pyright: ignore[reportPrivateUsage]
    assert [p.pattern for p in shapes] == list(CONTRACT.values())


def test_every_shared_pattern_is_covered_by_a_target() -> None:
    """A pattern added to the module without a caller here would escape the timing tests."""
    public = {n for n in text_rules.__all__ if isinstance(getattr(text_rules, n), re.Pattern)}
    used = {
        name
        for name in public
        for path in (
            "copilot/models/redaction.py",
            "observability/redaction.py",
            "audit/content_guard.py",
            "audit/siem.py",
        )
        if f"text_rules.{name}"
        in (_ROOT / "packages/core/neurosphere_core" / path).read_text(encoding="utf-8")
    }
    assert public == used
