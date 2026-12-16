"""Message text goes to ``/interactions`` and nowhere else, and never with a credential in it."""

from __future__ import annotations

import json
import logging
import secrets
from typing import Any

import httpx
import pytest
from neurosphere_connector_azure_monitor import CaptureAuthorization, GatewayContent
from neurosphere_contracts.telemetry.v1.content_envelope import ContentEnvelope
from neurosphere_core.classification import PLACEHOLDER_RE, RedactionFailed
from neurosphere_core.interactions import TRUNCATION_GUARD_CHARS
from neurosphere_workers.ingestion.gateway_poll import capture as capture_module
from neurosphere_workers.ingestion.gateway_poll.capture import content_envelope

from .gateway_capture_support import (
    DOMAIN,
    EVENTS,
    GUID,
    INTERACTIONS,
    SCOPE,
    SOURCE,
    canary,
    content_rig,
    counts,
    exchange,
    log_text,
)

_LABEL = "pass" + "word"
_DATA = {
    "cloud": "commercial",
    "source_id": SOURCE,
    "event_id": GUID,
    "event_time": "2026-10-29T10:05:00.000000Z",
}


def _prepared(item: GatewayContent, max_part_chars: int = 8192) -> tuple[str, bool]:
    """The prompt as sent, after the contract accepted the whole envelope."""
    authorization = CaptureAuthorization(SOURCE, DOMAIN, frozenset({"prompt"}), max_part_chars, 4)
    envelope = content_envelope(_DATA, item, authorization)
    assert not isinstance(envelope, str)
    (part,) = ContentEnvelope.model_validate(envelope).parts
    return part.text, bool(part.truncated)


def _token() -> str:
    return "gh" + "p_" + secrets.token_hex(18)


def _leaks(value: str, text: str) -> bool:
    """True when any 12-character piece of ``value`` is in ``text``."""
    return any(value[i : i + 12] in text for i in range(len(value) - 11))


@pytest.mark.parametrize(
    "failure", [None, 500, 429, httpx.ReadTimeout("slow"), RuntimeError("broken transport")]
)
async def test_content_is_only_ever_in_the_interactions_body(
    failure: int | Exception | None, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    marks = [canary(), canary()]
    rig, connector = content_rig(exchange(prompt=f"ask {marks[0]}", response=f"answer {marks[1]}"))
    if failure is not None:
        rig.edge.script = {INTERACTIONS: [failure], EVENTS: [202, 503]}  # the fallback fails too
    stored = await rig.run()

    sent = rig.edge.raw[rig.edge.routes.index(INTERACTIONS)]
    assert rig.edge.routes.count(INTERACTIONS) == 1
    elsewhere = [
        *(raw for raw in rig.edge.raw if raw != sent),
        log_text(caplog),
        stored.model_dump_json(),
        repr(stored),
        repr(connector.content),
        repr(vars(rig.poller)),
    ]
    for mark in marks:
        assert sent.count(mark) == 1
        assert not any(mark in text for text in elsewhere)


async def test_a_broken_content_read_is_logged_by_type_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    mark = canary()
    rig, connector = content_rig(exchange())
    connector.content = ValueError(f"unreadable {mark}")
    stored = await rig.run()
    assert counts(caplog)["content_read_failed"] == 1
    assert mark not in log_text(caplog) + stored.model_dump_json() + rig.edge.wire


@pytest.mark.parametrize("size", [32, 600])
async def test_labelled_credentials_never_reach_the_wire(size: int) -> None:
    value = secrets.token_hex(size // 2)
    mark = canary()
    message = json.dumps([{"role": "user", "content": json.dumps({_LABEL: value, "q": mark})}])
    rig, _ = content_rig(exchange(prompt=message, response=f"{_LABEL}={value}"))
    await rig.run()
    assert rig.edge.routes == [SCOPE, EVENTS, INTERACTIONS]
    assert mark in rig.edge.wire
    leaked = _leaks(value, rig.edge.wire)
    assert not leaked, "part of the credential was sent"


async def test_tokens_are_replaced_and_other_detections_are_left_to_the_edge() -> None:
    token = _token()
    rig, _ = content_rig(exchange(prompt=f"use {token} and mail ada@example.com"))
    await rig.run()
    (body,) = rig.edge.bodies(INTERACTIONS)
    text = body["content"]["parts"][0]["text"]
    leaked = _leaks(token, rig.edge.wire)
    assert not leaked
    assert PLACEHOLDER_RE.search(text) is not None
    assert "mail ada@example.com" in text


async def test_a_redaction_failure_drops_all_content_of_that_event_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    real = capture_module.redact
    bad, good = canary(), canary()

    def flaky(text: str, **kwargs: Any) -> Any:
        if bad in text:
            return RedactionFailed(reason="budget_exhausted")
        return real(text, **kwargs)

    monkeypatch.setattr(capture_module, "redact", flaky)
    rig, _ = content_rig(
        exchange("corr-bad", prompt="fine", response=bad), exchange("corr-good", prompt=good)
    )
    stored = await rig.run()
    assert rig.edge.batch_ids == [["corr-plain"], ["corr-bad"]]
    assert [b["event"]["id"] for b in rig.edge.bodies(INTERACTIONS)] == ["corr-good"]
    assert bad not in rig.edge.wire + log_text(caplog)
    assert stored.poll_status == "ok"
    seen = counts(caplog)
    assert (seen["redaction_failed"], seen["fallback"]) == (1, 1)


# -- size and characters -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("words", "limit", "expected"),
    [
        (20, 100, (100, False)),
        (1000, 100, (100 + TRUNCATION_GUARD_CHARS, True)),
        (9000, 32768, (32768, True)),
    ],
)
def test_a_long_part_is_cut_with_room_for_the_edge_guard(
    words: int, limit: int, expected: tuple[int, bool]
) -> None:
    text, truncated = _prepared(exchange(prompt="word " * words), limit)
    assert (len(text), truncated) == expected


def test_a_credential_across_the_cut_is_found_whole_and_its_placeholder_is_not_split() -> None:
    limit = 100 + TRUNCATION_GUARD_CHARS
    for lead in range(limit - 45, limit + 1, 3):
        token = _token()
        prompt = "a" * (lead % 2) + " b" * (lead // 2 - 1) + "  " + token + " tail" * 50
        text, truncated = _prepared(exchange(prompt=prompt), 100)
        assert truncated
        assert len(text) <= limit
        leaked = token[:12] in text
        assert not leaked
        assert "[[" not in PLACEHOLDER_RE.sub("", text)


def test_the_tail_of_a_message_the_connector_cut_is_not_sent() -> None:
    # The front half of a token is too short for any detector.
    half = _token()[:12]
    item = GatewayContent(GUID, prompt="word " * 200 + half, prompt_truncated=True)
    text, truncated = _prepared(item)
    assert truncated
    assert len(text) == 1000 + len(half) - TRUNCATION_GUARD_CHARS
    assert half not in text


def test_forbidden_characters_are_replaced() -> None:
    text, truncated = _prepared(exchange(prompt="a\x00b\x1fc\x7fd\ud800e\tf\r\n"))
    assert (text, truncated) == ("a b c d�e\tf\r\n", False)
