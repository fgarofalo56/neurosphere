"""PRP-111 item 3: credentials are replaced before content leaves the agent process.

Every secret-shaped value is built at runtime; none is a real credential.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import random
import secrets
import string
import uuid
from itertools import takewhile
from typing import Any

import httpx
import neurosphere_agent as ns
import pytest
from neurosphere_agent.capture import (
    CaptureOptions,
    capture_counters,
    capture_interaction,
    configure,
)
from neurosphere_agent.capture import counters as counters_module
from neurosphere_agent.capture import interaction as interaction_module
from neurosphere_agent.capture import redaction as redaction_module
from neurosphere_agent.capture import scope as scope_module
from neurosphere_agent.capture.redaction import prepare_part
from neurosphere_contracts.telemetry.v1.content_envelope import ContentEnvelope
from neurosphere_core.classification import (
    CREDENTIAL_CATEGORIES,
    PLACEHOLDER_RE,
    RedactionFailed,
    default_detector_set,
    placeholder,
)
from neurosphere_core.interactions import capture as core_capture

DOMAIN = "commercial:synthco:sandbox:domain:dom-001"
EVENT_ID = "0af7651916cd43dd8448eb211c80319c:b7ad6b7169203331"
CONTENT_PATH = "/api/v1/ingest/interactions"

_ALNUM = string.ascii_letters + string.digits


def _random(length: int, alphabet: str = _ALNUM) -> str:
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _segment(value: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")


def _jwt() -> str:
    return f"{_segment({'alg': 'RS256'})}.{_segment({'sub': _random(24)})}.{_random(86)}"


def _secrets() -> dict[str, tuple[str, str]]:
    """Category -> (the text it appears in, the secret inside it)."""
    key, jwt, vendor, bearer = _random(86) + "==", _jwt(), "sk-" + _random(40), _random(40)
    pem_body, password, url_password = _random(200), _random(20), _random(20)
    cloud = "AKIA" + _random(16, string.ascii_uppercase + string.digits)
    dashes = "-" * 5
    # Labels are assembled so the repository secret scan sees no credential shape (as in
    # packages/core/tests/content_detectors/synth.py).
    label = "PRIVATE" + " KEY"
    pem = f"{dashes}BEGIN {label}{dashes}\n{pem_body}\n{dashes}END {label}{dashes}"
    account = "DefaultEndpointsProtocol=https;AccountName=x;" + "Account" + "Key=" + key
    return {
        "private_key": (pem, pem_body),
        "jwt": (jwt, jwt),
        "bearer_token": (f"Authorization: Bearer {bearer}", bearer),
        "cloud_access_key": (cloud, cloud),
        "vendor_api_key": (vendor, vendor),
        "connection_string": (account, key),
        "url_with_credentials": (f"https://bob:{url_password}@db.example.test/x", url_password),
        "password_assignment": (f"password={password}", password),
    }


class Edge:
    def __init__(self, max_part_chars: int = 32768) -> None:
        self.requests: list[httpx.Request] = []
        self.max_part_chars = max_part_chars

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == CONTENT_PATH:
            return httpx.Response(202, json={"accepted": 1, "capture": "captured"})
        answer = {
            "allowed": True,
            "parts": ["prompt", "response", "tool_input", "tool_output", "system_instructions"],
            "max_part_chars": self.max_part_chars,
            "capture_policy_version": 1,
            "cache_ttl_seconds": 60,
        }
        return httpx.Response(200, json=answer)

    def wire(self) -> str:
        return b"\n".join(r.content for r in self.requests).decode()

    def parts(self) -> dict[str, dict[str, Any]]:
        bodies = [r.content for r in self.requests if r.url.path == CONTENT_PATH]
        content = json.loads(bodies[-1])["content"]
        return {p["part"]: p for p in content["parts"]}


def _start(edge: Edge) -> None:
    ns.init(
        agent_id="agent-1",
        ingest_url="https://edge.example.test",
        token="tok-" + uuid.uuid4().hex,
        transport=httpx.MockTransport(edge),
    )
    configure(CaptureOptions(enabled=True, domain_id=DOMAIN, source_id="src-1"))


@pytest.fixture(autouse=True)
def _reset() -> Any:
    ns.shutdown()
    configure(None)
    counters_module.reset()
    yield
    configure(None)
    ns.shutdown()


def _log_text(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(f"{r.getMessage()} {r.__dict__!r}" for r in caplog.records)


def _assert_absent(secret: str, *places: str) -> None:
    digest = hashlib.sha256(secret.encode()).hexdigest()
    for place in places:
        assert secret[:8] not in place
        assert digest not in place


def test_the_cases_cover_every_credential_category() -> None:
    assert set(_secrets()) == set(CREDENTIAL_CATEGORIES)


@pytest.mark.parametrize("category", sorted(CREDENTIAL_CATEGORIES))
def test_credential_is_replaced_and_the_rest_is_kept(
    category: str, caplog: pytest.LogCaptureFixture
) -> None:
    text, secret = _secrets()[category]
    canary = f"nscanary-{uuid.uuid4()}"
    edge = Edge()
    _start(edge)
    with caplog.at_level(logging.DEBUG):
        outcome = capture_interaction(
            EVENT_ID, prompt=f"{canary} see {text} end", tool_output=f"result: {text}"
        )
    assert outcome.captured
    parts = edge.parts()
    for name in ("prompt", "tool_output"):
        assert f"[[ns-redacted:{category}]]" in parts[name]["text"]
        assert parts[name]["truncated"] is False
    assert parts["prompt"]["text"].startswith(f"{canary} see ")
    _assert_absent(secret, edge.wire(), _log_text(caplog), repr(outcome))
    assert canary not in _log_text(caplog) + repr(outcome)
    assert outcome.redacted_credentials == 2
    assert capture_counters()["capture.redacted_credentials"] == 2


# --- long credentials ----------------------------------------------------------------------------

#: Labels are split so the repository secret scan sees no assignment. ``{}`` is the value.
_LONG_FRAMES = {
    "json": '{{"refresh_' + 'token": "{}"}}',
    "json_in_json": '{{\\"refresh_' + 'token\\": \\"{}\\"}}',
    "json_key_header": '{{"api-' + 'key": "{}", "n": 1}}',
    "single_quoted": "pass" + "word = '{}'",
    "unquoted": "see to" + "ken={} end",
    "assignment": "see pass" + "word={} end",
    "key_header": "see api-" + "key: {} end",
    "flag": "run --pass" + "word {} end",
}
_ALPHABETS = {
    "alnum": _ALNUM,
    "hex": "0123456789abcdef",
    "symbols": _ALNUM + ".~!$%&*;:/+=_-",
}


def _shared(left: str, right: str) -> int:
    """Length of the common start of two texts."""
    pairs = zip(left, right, strict=False)
    return sum(1 for _ in takewhile(lambda pair: pair[0] == pair[1], pairs))


def _residue(frame: str, value: str) -> int:
    """Characters left that are not the frame's own (a count, so no failure quotes one)."""
    part = prepare_part("tool_output", frame.format(value), 32768)
    assert part is not None
    kept = PLACEHOLDER_RE.sub("", part.text)
    before, after = (side.replace("{{", "{").replace("}}", "}") for side in frame.split("{}"))
    rest = kept[_shared(kept, before) :]
    # A value that ends like a label (``pwd=``) makes the frame's next word a second labelled
    # value, so that word is redacted too and only the start of ``after`` remains. No alphabet has
    # a blank or a quote, which ``after`` begins with, so this hides no value character.
    if after.startswith(rest):
        return 0
    return len(rest) - _shared(rest[::-1], after[::-1])


@pytest.mark.parametrize("alphabet", sorted(_ALPHABETS))
@pytest.mark.parametrize("frame", sorted(_LONG_FRAMES))
def test_a_long_credential_leaves_no_residue(frame: str, alphabet: str) -> None:
    # Core's labelled patterns stop at 512 value characters; sweep the lengths behind that.
    chars = _ALPHABETS[alphabet]
    rng = random.Random(f"{frame}-{alphabet}")  # noqa: S311 - seeded, so a failing length reproduces
    left = {}
    for size in (*range(500, 701), 1400, 5000):
        value = "x7" + "".join(rng.choice(chars) for _ in range(size - 2))
        residue = _residue(_LONG_FRAMES[frame], value)
        if residue:
            left[size] = residue
    assert left == {}


@pytest.mark.parametrize("tail", [";PWDW=", ".pwd=", "/passwd:"])
@pytest.mark.parametrize("size", [511, 512, 513, 567, 605])
def test_a_value_ending_like_a_label_leaves_no_residue(size: int, tail: str) -> None:
    value = "x7" + "q" * (size - 2 - len(tail)) + tail
    assert _residue(_LONG_FRAMES["flag"], value) == 0
    part = prepare_part("tool_output", _LONG_FRAMES["flag"].format(value), 32768)
    assert part is not None
    assert "qqqq" not in part.text
    assert tail not in part.text


@pytest.mark.parametrize("frame", sorted(_LONG_FRAMES))
def test_a_long_credential_is_not_on_the_wire(frame: str) -> None:
    value = _random(600)
    edge = Edge()
    _start(edge)
    outcome = capture_interaction(EVENT_ID, tool_output=_LONG_FRAMES[frame].format(value))
    assert outcome.captured
    wire = edge.wire()
    leaked = sum(value[i : i + 8] in wire for i in range(len(value) - 7))
    assert leaked == 0
    assert outcome.redacted_credentials == 1


def test_an_unlabelled_opaque_secret_is_replaced() -> None:
    part = prepare_part("prompt", f"use {_random(64)} now", 32768)
    assert part is not None
    assert part.redacted_credentials == 1
    same = part.text == f"use {placeholder('other')} now"
    assert same


def test_text_around_a_long_credential_is_kept() -> None:
    label = "to" + "ken"
    long_path = "/".join(["docs"] * 200)
    value = _random(600, "abcdef")
    text = f'{{"path": "{long_path}", "{label}": "{value}", "next": "kept"}}'
    part = prepare_part("tool_input", text, 32768)
    assert part is not None
    hidden = placeholder("password_assignment")
    expected = f'{{"path": "{long_path}", "{label}": {hidden}, "next": "kept"}}'
    same = part.text == expected
    assert same


def test_other_detected_types_are_left_to_the_server() -> None:
    edge = Edge()
    _start(edge)
    card = "4111" + " 1111" * 3
    text = f"mail jo@example.test from 10.1.2.3 paid with {card}"
    outcome = capture_interaction(EVENT_ID, prompt=text)
    assert outcome.captured
    assert edge.parts()["prompt"]["text"] == text


@pytest.mark.parametrize("limit", range(60, 340, 23))
def test_a_credential_across_the_cut_is_found_whole(limit: int) -> None:
    jwt = _jwt()
    edge = Edge(max_part_chars=limit)
    _start(edge)
    outcome = capture_interaction(EVENT_ID, prompt="word " * 118 + jwt + " tail" * 200)
    sent = edge.parts()["prompt"]
    assert outcome.truncated_parts == ("prompt",)
    assert sent["truncated"] is True
    assert len(sent["text"]) <= limit + redaction_module.TRUNCATION_GUARD_CHARS
    _assert_absent(jwt, edge.wire())
    # Never a partial placeholder.
    assert "[[" not in sent["text"].replace(placeholder("jwt"), "")


def _stored_by_core(part: redaction_module.PreparedPart, limit: int) -> dict[str, Any]:
    """The part as the edge's pipeline would store it under a policy with this limit."""
    target = core_capture.CaptureTarget(
        policy_id="pol-1",
        policy_version=1,
        domain_id=DOMAIN,
        source_id="src-1",
        detector_set_version=default_detector_set().version,
        retention_days=30,
        max_per_minute=60,
        max_part_chars=limit,
    )
    store: Any = None  # redaction never reaches the store
    extracted = core_capture.ExtractedPart("prompt", part.text, part.truncated)
    body = core_capture.ExtractedBody((extracted,))
    outcome = core_capture.CapturePipeline(store)._redact(body, target)
    return outcome.parts[0]


@pytest.mark.parametrize("extra", [1, 300, 512, 513, 5000])
@pytest.mark.parametrize("limit", [256, 512, 8192])
def test_a_long_part_is_stored_up_to_the_policy_limit(limit: int, extra: int) -> None:
    text = ("word " * 3000)[: limit + extra]
    part = prepare_part("prompt", text, limit)
    assert part is not None
    assert len(part.text) <= limit + core_capture.TRUNCATION_GUARD_CHARS
    stored = _stored_by_core(part, limit)
    assert limit - 5 <= len(stored["text"]) <= limit  # core cuts back to the last blank
    assert stored["truncated"] is True


def test_a_part_over_the_policy_limit_is_reported_as_truncated() -> None:
    edge = Edge(max_part_chars=256)
    _start(edge)
    outcome = capture_interaction(EVENT_ID, prompt="a " * 150, response="b " * 100)
    # Sent whole and not flagged: the edge would drop the guard from a flagged part.
    assert edge.parts()["prompt"]["truncated"] is False
    assert outcome.truncated_parts == ("prompt",)


def test_the_tail_of_a_bounded_raw_text_is_never_sent() -> None:
    # Credentials ahead of it shrink the text so far that the raw cut falls inside the limit.
    filler = "\n".join(f"password={_random(500)}" for _ in range(240))
    room = redaction_module.RAW_PART_CHARS - len(filler) - 1
    assert room > 600
    tail = "AKIA" + _random(16, string.ascii_uppercase + string.digits)
    lead = "a " * ((room - 12) // 2)
    text = f"{filler}\n{lead}"
    text += " " * (redaction_module.RAW_PART_CHARS - 12 - len(text)) + tail
    part = prepare_part("prompt", text, 32768)
    assert part is not None
    assert part.truncated
    assert len(part.text) < 32768  # the limit did not hide the tail
    assert tail[:8] not in part.text
    assert "a a a" in part.text


def test_control_characters_and_surrogates_still_fit_the_envelope() -> None:
    edge = Edge()
    _start(edge)
    text = "a" + chr(0) + "b" + chr(0xD800) + "c\td\r\n" + chr(0x7F) + chr(0x1F600)
    outcome = capture_interaction(EVENT_ID, prompt=text)
    assert outcome.captured
    body = json.loads(edge.requests[-1].content)
    ContentEnvelope.model_validate(body["content"])
    assert body["content"]["parts"][0]["text"] == f"a b{chr(0xFFFD)}c\td\r\n {chr(0x1F600)}"


def test_five_full_parts_stay_under_the_edge_body_cap() -> None:
    edge = Edge()
    _start(edge)
    text = chr(0x1F600) * 40_000
    names = ("prompt", "response", "tool_input", "tool_output", "system_instructions")
    outcome = capture_interaction(EVENT_ID, **dict.fromkeys(names, text))
    assert outcome.captured
    assert len(edge.requests[-1].content) < 1_048_576
    assert all(len(p["text"]) == 32768 for p in edge.parts().values())


def test_redaction_failure_drops_everything(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(*args: Any, **kwargs: Any) -> RedactionFailed:
        return RedactionFailed(reason="budget_exhausted")

    monkeypatch.setattr(redaction_module, "redact", fail)
    edge = Edge()
    _start(edge)
    canary = f"nscanary-{uuid.uuid4()}"
    with caplog.at_level(logging.DEBUG):
        outcome = capture_interaction(EVENT_ID, prompt=canary)
    assert outcome.reason == "redaction_failed"
    assert CONTENT_PATH not in [r.url.path for r in edge.requests]
    assert canary not in edge.wire() + _log_text(caplog) + repr(outcome)
    assert capture_counters()["capture.failed"] == 1


def test_unexpected_error_is_contained_and_not_described(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(part: str, text: str, limit: int) -> None:
        raise RuntimeError(text)

    monkeypatch.setattr(interaction_module, "prepare_part", boom)
    edge = Edge()
    _start(edge)
    canary = f"nscanary-{uuid.uuid4()}"
    with caplog.at_level(logging.DEBUG):
        outcome = capture_interaction(EVENT_ID, prompt=canary)
    assert outcome.reason == "internal_error"
    assert canary not in edge.wire() + _log_text(caplog) + repr(outcome)
    assert capture_counters()["capture.failed"] == 1


def test_non_text_part_is_refused() -> None:
    edge = Edge()
    _start(edge)
    bad: Any = {"query": "x"}
    outcome = capture_interaction(EVENT_ID, tool_input=bad)
    assert outcome.reason == "invalid_input"
    assert CONTENT_PATH not in [r.url.path for r in edge.requests]


def test_prepared_part_repr_has_no_text() -> None:
    canary = f"nscanary-{uuid.uuid4()}"
    part = prepare_part("prompt", canary, 100)
    assert part is not None
    assert part.text == canary
    assert canary not in repr(part)


def test_limits_mirror_core() -> None:
    assert redaction_module.RAW_PART_CHARS == core_capture.RAW_PART_CHARS
    assert redaction_module.TRUNCATION_GUARD_CHARS == core_capture.TRUNCATION_GUARD_CHARS
    assert scope_module.MAX_PART_CHARS == core_capture.MAX_PART_CHARS
