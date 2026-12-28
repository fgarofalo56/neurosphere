"""Shared corpus for the redaction rule sets: one builder per kind of value.

Every credential-shaped value is assembled at run time. ``CREDENTIALS`` reuses the seeded
generators of the PRP-101 detector suite (loaded by path, as ``tests/security/content_redaction``
does); ``PERSONAL`` and ``LOOK_ALIKES`` are built here.
"""

from __future__ import annotations

import hashlib
import importlib.util
import random
import sys
import uuid
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, cast

__all__ = [
    "AGGREGATE_ID",
    "CONTEXTS",
    "CREDENTIALS",
    "LOOK_ALIKES",
    "PERSONAL",
    "Sample",
    "random_texts",
    "samples",
    "secret_of",
]

_ROOT: Final = Path(__file__).resolve().parents[3]
_SYNTH_NAME: Final = "ns_issue408_synth"


def _load_synth() -> Any:
    if _SYNTH_NAME in sys.modules:
        return sys.modules[_SYNTH_NAME]
    path = _ROOT / "packages" / "core" / "tests" / "content_detectors" / "synth.py"
    spec = importlib.util.spec_from_file_location(_SYNTH_NAME, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[_SYNTH_NAME] = module
    spec.loader.exec_module(module)
    return module


_SYNTH: Final = _load_synth()
CREDENTIALS: Final = cast(
    "Mapping[str, Callable[[random.Random], str]]", _SYNTH.CREDENTIAL_GENERATORS
)
secret_of: Final = cast("Callable[[str, str], str]", _SYNTH.secret_value)

_HEX: Final = "0123456789abcdef"
_KEY_CHARS: Final = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def _run(rng: random.Random, alphabet: str, size: int) -> str:
    return "".join(rng.choices(alphabet, k=size))


def _digits(rng: random.Random, size: int) -> str:
    return _run(rng, "0123456789", size)


def _card(rng: random.Random, sep: str) -> str:
    return sep.join(_digits(rng, 4) for _ in range(4))


def _aggregate_id(rng: random.Random) -> str:
    return "agg-" + hashlib.sha256(_run(rng, _HEX, 8).encode()).hexdigest()[:40]


AGGREGATE_ID: Final = _aggregate_id

#: Personal data and opaque values the old rule sets were written for.
PERSONAL: Final[Mapping[str, Callable[[random.Random], str]]] = {
    "email": lambda r: f"{_run(r, 'abcxyz', 6)}.{_run(r, 'abc', 4)}+tag@mail.example.org",
    "guid": lambda r: str(uuid.UUID(int=r.getrandbits(128), version=4)),
    "guid_upper": lambda r: str(uuid.UUID(int=r.getrandbits(128), version=4)).upper(),
    "ssn_shape": lambda r: "-".join((_digits(r, 3), _digits(r, 2), _digits(r, 4))),
    "phone_e164": lambda r: "+4" + _digits(r, 11),
    "phone_us": lambda r: f"(555) 1{_digits(r, 2)}-{_digits(r, 4)}",
    "card_spaced": lambda r: _card(r, " "),
    "card_dashed": lambda r: _card(r, "-"),
    "long_number": lambda r: "7" + _digits(r, 15),
    "address": lambda r: f"{r.randint(1, 99999)} North Oak Street",
    "person_id": lambda r: "commercial:acme:entra:person:p-" + _run(r, _HEX, 32),
    "sha256": lambda r: hashlib.sha256(_run(r, _HEX, 8).encode()).hexdigest(),
    "sha1": lambda r: _run(r, _HEX, 40),
    "opaque_40": lambda r: _run(r, _KEY_CHARS, 40),
    "slug_long": lambda r: "quarterly-review-of-the-regional-support-desk-" + _run(r, "abc", 5),
    "short_bearer": lambda r: "bear" + "er " + _run(r, _HEX, 5),
    "named_secret": lambda r: "db_sec" + "ret: " + _run(r, _HEX, 9),
    "json_named_secret": lambda r: '"refresh_tok' + 'en": "' + _run(r, _HEX, 12) + '"',
    "passcode": lambda r: "pass" + "code " + _digits(r, 6),
    "pin": lambda r: "pin is " + _digits(r, 4),
    "auth_header": lambda r: "Authorization: Basic " + _run(r, _KEY_CHARS, 20),
    "prompt_field": lambda r: "prompt=" + _run(r, _HEX, 10),
}

#: Values nobody wants masked. The table records what each set does with them today.
LOOK_ALIKES: Final[Mapping[str, str]] = {
    "date": "released on 2026-11-24",
    "time": "at 2026-11-24T10:20:30Z",
    "version": "version 1.1.0 shipped",
    "money": "3 items cost $19.99",
    "count": "42 requests in 5 minutes",
    "max_tokens": "max_tokens: 100",
    "token_count": "token_count: 5",
    "phrase": "the secret manager is down",
    "canonical_id": "commercial:contoso:foundry:agent:invoice-helper",
    "short_url": "see https://learn.example.org/aks/start",
    "short_hash": "commit 560dc0e9a1b2",
    "slug": "dis" + "k-encryption-set-configuration",
    "marker": "see [cite:r3] and [id]",
}

CONTEXTS: Final[Mapping[str, str]] = {
    "prose": "Please use {} for the nightly job.",
    "json": '{{"note": "{}", "n": 1}}',
    "env": "NS_JOB_NOTE={}\n",
    "log": "2026-11-24T10:00:00Z INFO detail={} status=ok",
    "glued": "x{}y",
    "end": "value {}",
}


@dataclass(frozen=True, slots=True)
class Sample:
    label: str
    text: str
    value: str


def samples(seeds: int = 3) -> Iterator[Sample]:
    """Every kind in every context. Labels never hold the value."""
    for kind, build in {**CREDENTIALS, **PERSONAL}.items():
        for seed in range(seeds):
            value = build(random.Random(f"408:{kind}:{seed}"))
            for name, template in CONTEXTS.items():
                yield Sample(f"{kind}/{seed}/{name}", template.format(value), value)


_GLUE: Final = (
    " ", " ", "\n", ".", "-", "_", ":", "=", ": ", " = ", '"', "'", "@", "/", "+", ",", ";", "(",
    ")", "[", "eyJ", "token", "secret", "password", "api_key", "count", "max_", "pin", " is ",
    "https://", "é", "\t", "bearer ", "sig=", "%", "agg", "1", "23", "a", "xy.com", "sk-",
)  # fmt: skip


def random_texts(count: int, tag: str) -> Iterator[str]:
    """Seeded strings made of separators, label words, short runs and corpus values."""
    builders = [*CREDENTIALS.values(), *PERSONAL.values()]
    for index in range(count):
        rng = random.Random(f"408:{tag}:{index}")
        parts: list[str] = []
        for _ in range(rng.randint(2, 14)):
            pick = rng.random()
            if pick < 0.65:
                parts.append(rng.choice(_GLUE))
            elif pick < 0.9:
                parts.append(_run(rng, "abcXYZ019._-", rng.randint(1, 9)))
            else:
                parts.append(rng.choice(builders)(rng))
        yield "".join(parts)
