"""PRP-111 item 1c: ``redact`` leaves nothing of a long labelled credential.

Runs under the default time budget and under every configuration, through the real engine. The
full length sweep is in ``packages/core/tests/content_detectors/test_whole_values.py``. Values
are built at runtime; a failure names the case, never a value.
"""

from __future__ import annotations

import json
import random
from typing import Final

import pytest
from neurosphere_core.classification import (
    Redacted,
    RedactionConfig,
    default_detector_set,
    redact,
)

DETECTORS: Final = default_detector_set()
_LABEL: Final = "pass" + "word"
_HEX: Final = "0123456789abcdef"
_SIZES: Final = (513, 540, 600, 1400, 20_000, 100_000)
_TAIL: Final = ', "model": "gpt", "note": "kept text"}'


def _hex(rng: random.Random, size: int) -> str:
    return "".join(rng.choices(_HEX, k=size))


def _phrase(rng: random.Random, size: int) -> str:
    words: list[str] = []
    while sum(map(len, words)) + len(words) < size:
        words.append("".join(rng.choices("bcdfghjklmnpqrstvwz", k=rng.randint(3, 9))))
    return " ".join(words)


def _documents(value: str) -> dict[str, str]:
    inner = json.dumps({_LABEL: value, "n": 1})
    return {
        "json": json.dumps({_LABEL: value})[:-1] + _TAIL,
        "tool-arguments": json.dumps({"arguments": inner})[:-1] + _TAIL,
        "tool-arguments-twice": json.dumps({"a": json.dumps({"b": inner})})[:-1] + _TAIL,
        "flag": json.dumps({"cmd": f'deploy --{_LABEL} "{value}" --verbose'})[:-1] + _TAIL,
        "chain": json.dumps({"cmd": f'{_LABEL}: client_secret = "{value}"'})[:-1] + _TAIL,
    }


@pytest.mark.parametrize("mode", ["redact", "keep"])
@pytest.mark.parametrize("size", _SIZES)
def test_long_labelled_values_never_leak(size: int, mode: str) -> None:
    config = RedactionConfig(default_mode="redact" if mode == "redact" else "keep")
    rng = random.Random(f"long:{size}")
    for shape, value in (("hex", _hex(rng, size)), ("phrase", _phrase(rng, size))):
        for name, text in _documents(value).items():
            tag = f"{name}/{shape}/{size}"
            result = redact(text, part="tool_input", config=config, detector_set=DETECTORS)
            if not isinstance(result, Redacted):
                pytest.fail(f"{tag}: {result.reason}", pytrace=False)
            output = result.text
            windows = {output[i : i + 8] for i in range(len(output) - 7)}
            leaked = sum(w in value for w in windows)
            if leaked:
                pytest.fail(f"{tag}: {leaked} windows survived", pytrace=False)
            if not output.endswith(_TAIL):
                pytest.fail(f"{tag}: text after the value was not kept", pytrace=False)
            assert [f.count for f in result.findings] == [1], tag
