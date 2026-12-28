# ruff: noqa: S311 - seeded, reproducible synthetic data, not cryptography
"""Issues 389 and 409: format variants, narrower identifier rules, marks and large counts.

Values are built at run time; a failure names the case, never the value.
"""

from __future__ import annotations

import base64
import hashlib
import json
import random
import string
import time
import unicodedata
from typing import Final

import pytest
from neurosphere_core.classification import (
    Detector,
    Redacted,
    RedactionBudget,
    RedactionConfig,
    default_detector_set,
    placeholder,
    redact,
    secret_detectors,
)
from neurosphere_core.classification.detectors.identifiers import (
    _IBAN_LENGTHS,  # pyright: ignore[reportPrivateUsage]
    IbanDetector,
    IpAddressDetector,
    iban_valid,
)
from neurosphere_core.classification.detectors.secret_detectors import (
    BearerTokenDetector,
    ConnectionStringDetector,
    OpaqueSecretDetector,
    PasswordAssignmentDetector,
    UrlWithCredentialsDetector,
    VendorApiKeyDetector,
)
from neurosphere_core.interactions.capture import RAW_PART_CHARS

SET: Final = default_detector_set()
CONFIG: Final = RedactionConfig()
_ALNUM: Final = string.ascii_letters + string.digits
_BS: Final = chr(92)
_PWD: Final = "p" + "wd="


def _canary(seed: int, size: int, alphabet: str = _ALNUM) -> str:
    return "".join(random.Random(f"409:{seed}").choices(alphabet, k=size))


def _redacted(text: str, budget: RedactionBudget | None = None) -> str:
    result = redact(
        text, part="prompt", config=CONFIG, detector_set=SET, budget=budget or RedactionBudget()
    )
    assert isinstance(result, Redacted), "redaction failed"
    return result.text


def _found(detector: Detector, text: str) -> list[str]:
    return [text[m.start : m.end] for m in detector.find(text)]


# --- issue 389: variants the contract patterns do not list --------------------------------------

_WORD: Final = "Bear" + "er"
_ACCOUNT: Final = "account" + "key"


@pytest.mark.parametrize(
    "template",
    [
        "{upper}:{value}",
        "{word}: {value}",
        "{word}={value}",
        "{word}\n{value}",
        "{word}\r\n  {value}",
        '"{word}": "{value}"',
        "{word}\\n{value}",
        "{word}\n:\n{value}",
    ],
)
def test_bearer_variants(template: str) -> None:
    value = _canary(1, 24)
    text = template.format(word=_WORD, upper=_WORD.upper(), value=value)
    assert _found(BearerTokenDetector(), text) == [value], template
    assert value not in _redacted(text), template


def test_prose_on_the_line_after_bearer_is_kept() -> None:
    for text in (
        f"the {_WORD.lower()}\nresponsible for delivery",
        f"{_WORD}\nCertificates are renewed.",
        f"{_WORD}: [[ns-redacted:bearer_token]]",
    ):
        assert _found(BearerTokenDetector(), text) == []


@pytest.mark.parametrize(
    "template",
    [
        "{name}={value}",
        "{upper} = {value}",
        "{name}%3D{value}",
        "{name}%253d{value}",
        "https://h.example/c?sv=1&si" + "g%3D{value}",
        "url=https%3A%2F%2Fh.example%2Fc%3Fsi" + "g%3D{value}%26se%3D1",
        "SI" + "G%3d{value}",
    ],
)
def test_connection_string_variants(template: str) -> None:
    value = _canary(2, 44)
    text = template.format(name=_ACCOUNT, upper=_ACCOUNT.upper(), value=value)
    assert any(value in found for found in _found(ConnectionStringDetector(), text)), template
    output = _redacted(text)
    assert value[:8] not in output and value[-8:] not in output, template


@pytest.mark.parametrize("scheme", ["https", "HTTP", "mongodb+srv", "redis", "ssh"])
def test_username_only_url(scheme: str) -> None:
    login = _canary(3, 20)
    text = f"clone {scheme}://{login}@h.example/path now"
    (match,) = UrlWithCredentialsDetector().find(text)
    assert text[match.start : match.end] == f"{scheme}://{login}@"
    assert match.confidence == "medium"
    assert login not in _redacted(text)


@pytest.mark.parametrize(
    "text",
    [
        "https://h.example/path/@name",
        "https://h.example?owner=team@example",
        "https://h.example#a@b",
        "abfss://bronze@account.dfs.core.windows.net/raw",
        "wasbs://logs@account.blob.core.windows.net/x",
        "git+ssh://git@github.example/org/repo",
        "https://[[ns-redacted:url_with_credentials]]@h",
        "https://@h.example/",
    ],
)
def test_addresses_without_a_login_are_not_url_credentials(text: str) -> None:
    assert _found(UrlWithCredentialsDetector(), text) == []


# --- issue 409: coverage ---------------------------------------------------------------------


def _key_body(seed: int) -> str:
    return "aB3" + _canary(seed, 24)


@pytest.mark.parametrize("glue", ["x", "7", "note", "KEY"])
def test_vendor_keys_glued_after_letters_or_digits(glue: str) -> None:
    for index, prefix in enumerate(("s" + "k_", "p" + "k_", "s" + "k_live_", "xo" + "xb-")):
        body = _key_body(40 + index)
        text = f"{glue}{prefix}{body}"
        assert _found(VendorApiKeyDetector(), text) == [prefix + body], (glue, index)
        assert body not in _redacted(text)


def test_names_that_end_like_a_key_prefix_are_kept() -> None:
    for text in (
        "task_customer_order_identifier",
        "disk_encryption_set_configuration",
        "desk_0123456789012345678",
        "task_01HXYZABCDEFGHJKMNPQRS",
        "risk_" + "a" * 30,
    ):
        assert _found(VendorApiKeyDetector(), text) == [], text


def test_escaped_json_value_with_an_escaped_quote_is_whole() -> None:
    label = "pass" + "word"
    for size in (2, 20, 400):
        head, rest = _canary(50, size), _canary(51, size)
        inner = json.dumps({label: f'{head}"{rest}', "next": "kept text"})
        for text in (json.dumps({"arguments": inner}), json.dumps(json.dumps({"a": inner}))):
            output = _redacted(text)
            assert head not in output and rest not in output, size
            assert "kept text" in output and "next" in output, size


def test_escaped_value_without_its_closing_quote_keeps_the_old_end() -> None:
    """Nothing certain closes the value, so the text after the inner quote is not taken."""
    label = "pass" + "word"
    text = f'{label}={_BS}"abc{_BS * 3}" and then more prose'
    assert _found(PasswordAssignmentDetector(), text) == [f'{_BS}"abc{_BS * 3}"']


def _marked(value: str, mark: str, every: int) -> str:
    out: list[str] = []
    for index, char in enumerate(value):
        out.append(char)
        if index % every == every - 1:
            out.append(mark)
    return "".join(out)


def _mark_cases() -> dict[str, str]:
    return {
        "aws": "AK" + "IA" + _canary(60, 16, string.ascii_uppercase + "234567"),
        "github": "gh" + "p_" + _canary(61, 36),
        "vendor": "s" + "k-" + _canary(62, 40),
        "jwt": "ey" + "J" + _canary(63, 20) + "." + _canary(64, 30) + "." + _canary(65, 20),
        "opaque": _canary(66, 64),
        "sas": "si" + "g=" + _canary(67, 44),
    }


@pytest.mark.parametrize("mark", ["\u0301", "\u0308", "\u0327", "\u20dd", "\u0301\u0302"])
@pytest.mark.parametrize("name", sorted(_mark_cases()))
def test_marks_inside_a_value_do_not_hide_it(name: str, mark: str) -> None:
    value = _mark_cases()[name]
    for every in (3, 7):
        text = f"use {_marked(value, mark, every)} for the café job"
        output = _redacted(text)
        plain = "".join(
            c for c in unicodedata.normalize("NFD", output) if not unicodedata.combining(c)
        )
        survivors = [i for i in range(len(value) - 5) if value[i : i + 6] in plain]
        assert not survivors, (name, every)
        assert output.startswith("use ") and output.endswith(" for the café job"), (name, every)


def test_accented_and_non_latin_text_is_unchanged() -> None:
    for text in (
        "L'équipe régionale a envoyé 42 notes à Zürich déjà.",
        "Nguyễn đã gửi báo cáo cho nhóm.",
        "हिन्दी में रिपोर्ट भेजी गई।",
        "الْعَرَبِيَّةُ",
        "x\u0301y\u0301z\u0301 marks on their own",
        "\u0301 at the start",
    ):
        assert _redacted(text) == unicodedata.normalize("NFKC", text), ascii(text[:8])


def test_a_span_takes_the_mark_after_its_last_character() -> None:
    key = _mark_cases()["aws"]
    for tail in ("", "\u0327", "\u0327\u0323"):
        output = _redacted(f"é a\u0327 {key}2\u0327{tail} é"[:-2].replace(f"{key}2", key))
        assert output == unicodedata.normalize("NFKC", "é a\u0327 ") + placeholder(
            "cloud_access_key"
        ), len(tail)


# --- issue 409: precision -------------------------------------------------------------------


def _iban(rng: random.Random, country: str, length: int) -> str:
    bban = "".join(rng.choices(string.ascii_uppercase + string.digits, k=length - 4))
    numeric = "".join(str(int(c, 36)) for c in bban + country + "00")
    return f"{country}{98 - int(numeric) % 97:02d}{bban}"


def test_every_country_length_is_found_in_either_case() -> None:
    rng = random.Random(409)
    for country, length in _IBAN_LENGTHS.items():
        value = _iban(rng, country, length)
        grouped = " ".join(value[i : i + 4] for i in range(0, length, 4))
        for shown in (value, value.lower(), grouped):
            assert _found(IbanDetector(), f"to {shown}.") == [shown], country
        wrong = _iban(rng, country, length + 1 if length < 34 else length - 1)
        assert iban_valid(wrong) and _found(IbanDetector(), wrong) == [], country


def test_an_unknown_country_counts_in_upper_case_only() -> None:
    value = _iban(random.Random(1), "ZZ", 24)
    assert _found(IbanDetector(), value) == [value]
    assert _found(IbanDetector(), value.lower()) == []


def test_md5_shaped_hex_is_not_an_iban() -> None:
    rng = random.Random(2)
    reported = valid = 0
    for _ in range(20_000):
        text = "".join(rng.choices("abcdef", k=2) + rng.choices(string.digits, k=2))
        text += "".join(rng.choices("0123456789abcdef", k=28))
        valid += iban_valid(text)
        reported += bool(IbanDetector().find(text))
    assert valid > 100  # what version 1.0.0 reported
    assert reported == 0


@pytest.mark.parametrize(
    "text", ["a::b", "dead::beef", "10:30::", "x[1::]", "fe::", "::", "std::cafe", "0::"]
)
def test_slices_and_scopes_are_not_addresses(text: str) -> None:
    assert _found(IpAddressDetector(), text) == []


@pytest.mark.parametrize(
    "address",
    ["::1", "fe80::1", "2001:db8::", "2001:db8::a", "a:b::c", "a1::", "::ffff:10.0.0.1", "ff02::1"],
)
def test_short_addresses_are_still_reported(address: str) -> None:
    assert _found(IpAddressDetector(), f"at {address} now") == [address]


def _public_runs() -> dict[str, str]:
    raw = hashlib.sha512(b"409").digest()
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + raw).decode()
    return {
        "sri sha256": "sha256-" + base64.b64encode(raw[:32]).decode(),
        "sri sha384": "sha384-" + base64.b64encode(raw[:48]).decode(),
        "sri sha512": "sha512-" + base64.b64encode(raw).decode(),
        "png data uri": "data:image/png;base64," + png,
        "gif data uri": "data:image/gif;base64," + base64.b64encode(b"GIF89a" + raw).decode(),
        "labelled sha256": "IMAGE_SHA256=" + raw[:32].hex(),
        "labelled commit": "GIT_COMMIT=" + raw[:20].hex(),
        "labelled digest": "Layer_Digest=" + raw.hex(),
    }


@pytest.mark.parametrize("name", sorted(_public_runs()))
def test_public_shapes_are_kept(name: str) -> None:
    text = f'<x value="{_public_runs()[name]}">'
    assert _found(OpaqueSecretDetector(), text) == []


def test_near_misses_of_a_public_shape_are_redacted() -> None:
    raw = hashlib.sha512(b"410").digest()
    b64 = base64.b64encode(raw).decode()
    near = {
        "sri of another length": "sha256-" + b64,
        "sri with a suffix": "sha384-" + base64.b64encode(raw[:48]).decode() + "/x",
        "unknown algorithm": "sha999-" + base64.b64encode(raw[:32]).decode(),
        "data uri with other bytes": "data:image/png;base64," + b64,
        "data uri of another type": "data:text/plain;base64,iVBORw0KGgo" + b64,
        "image bytes without the uri": "iVBORw0KGgo" + b64,
        "cipher label": "ENCRYPTION" + "_KEY=" + raw[:32].hex(),
        "plain label": "NOTE=" + raw[:32].hex(),
        "digest label, other content": "IMAGE_SHA256=" + b64[:64],
    }
    for name, text in near.items():
        assert _found(OpaqueSecretDetector(), f'"{text}"'), name


# --- issue 409: engine ----------------------------------------------------------------------


def test_more_findings_than_the_contract_counts_are_capped_not_failed() -> None:
    size = 100_005
    text = "a@b.cc " * size
    result = redact(
        text,
        part="prompt",
        config=CONFIG,
        detector_set=SET,
        budget=RedactionBudget(max_seconds=120),
    )
    assert isinstance(result, Redacted)
    (finding,) = result.findings
    assert finding.count == 100_000
    assert result.text.count(placeholder("email_address")) == size
    assert "a@b.cc" not in result.text


def test_the_largest_capture_part_fits_the_default_budget_with_headroom() -> None:
    prose = "L'équipe régionale a étudié le rapport trimestriel et envoyé 42 notes. "
    text = (prose * (RAW_PART_CHARS // len(prose) + 1))[:RAW_PART_CHARS]
    best = float("inf")
    for _ in range(3):
        started = time.perf_counter()
        _redacted(text)
        best = min(best, time.perf_counter() - started)
    assert best < RedactionBudget().max_seconds / 2


# --- linear time of the changed patterns ------------------------------------------------------

_GROWTH: Final[dict[str, tuple[str, str]]] = {
    "bearer then newlines": (_WORD, "\n"),
    "bearer and colons": ("", _WORD + ":"),
    "bearer newline words": ("", _WORD + "\n"),
    "bearer escaped newlines": (_WORD, _BS + "n"),
    "encoded signatures": ("", "si" + "g%3D"),
    "encoded percent": ("sig", "%25"),
    "scheme and logins": ("", "a://b"),
    "logins": ("a://", "b@"),
    "login without a host": ("https://", "a"),
    "glued prefixes": ("", "sk_"),
    "glued prefix words": ("x", "sk_live_"),
    "slack prefixes": ("", "xoxb-"),
    "escaped values": ("", _PWD + _BS + '"' + _BS * 3 + '"'),
    "escaped values closed": ("", _PWD + _BS + '"a' + _BS * 3 + '"b' + _BS + '" '),
    "escaped openings": ("", _PWD + _BS + '"a' + _BS * 3 + '" '),
    "digest labels": ("", "A_"),
    "digest assignments": ("", "sha256="),
    "integrity": ("", "sha256-"),
}


def _best(detector: Detector, text: str) -> float:
    best = float("inf")
    for _ in range(3):
        started = time.perf_counter()
        detector.find(text)
        best = min(best, time.perf_counter() - started)
    return best


@pytest.mark.parametrize("name", sorted(_GROWTH))
def test_changed_patterns_grow_linearly(name: str) -> None:
    prefix, unit = _GROWTH[name]
    for detector in secret_detectors():
        small, large = (
            _best(detector, prefix + unit * (size // len(unit))) for size in (50_000, 400_000)
        )
        # About 8 when linear, 64 when quadratic; the constant absorbs timer noise.
        assert large < 24 * small + 0.05, f"{detector.detector_id}: {small:.4f} to {large:.4f} s"


@pytest.mark.parametrize("unit", ["\u0301", "e\u0301", "a\u0301\u0301", "\u00e9", "\u0905\u0301"])
def test_removing_marks_grows_linearly(unit: str) -> None:
    def run(size: int) -> float:
        started = time.perf_counter()
        _redacted("a" + unit * (size // len(unit)), RedactionBudget(max_seconds=60))
        return time.perf_counter() - started

    small, large = (min(run(size) for _ in range(3)) for size in (25_000, 200_000))
    assert large < 24 * small + 0.1, f"{small:.4f} to {large:.4f} s"
