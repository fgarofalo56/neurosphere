"""PRP-111 item 2: ``POST /capture-scope`` (acceptance criterion 8)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from interaction_capture_edge import edge_helpers as h  # pyright: ignore[reportMissingImports]
from neurosphere_api.ingest.service import CAPTURE_SCOPE_CACHE_TTL_SECONDS

from .content_route_helpers import OFF_MODES, PREFIXES, make_edge

ROUTE = "/capture-scope"
QUESTION = {"domain_id": h.DOMAIN, "source_id": h.SOURCE}
NOT_ALLOWED = {
    "allowed": False,
    "parts": [],
    "max_part_chars": 0,
    "capture_policy_version": None,
    "cache_ttl_seconds": 60,
}


@pytest.mark.parametrize("prefix", PREFIXES)
async def test_an_approved_policy_is_allowed_with_exactly_five_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: str
) -> None:
    policy = h.policy_doc(
        parts=["tool_input", "response", "prompt"],  # answered in the stable part order
        max_part_chars=1234,
        sampling={"rate": 1e-9, "max_per_minute": 1},  # not disclosed
    )
    edge = await make_edge(tmp_path, monkeypatch, policies=[policy])

    response = await edge.post(ROUTE, QUESTION, prefix=prefix)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "allowed": True,
        "parts": ["prompt", "response", "tool_input"],
        "max_part_chars": 1234,
        "capture_policy_version": h.POLICY_VERSION,
        "cache_ttl_seconds": CAPTURE_SCOPE_CACHE_TTL_SECONDS,
    }
    assert edge.publisher.messages == []


async def test_max_part_chars_defaults_like_the_capture_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch, policies=[h.policy_doc(max_part_chars=None)])
    assert (await edge.post(ROUTE, QUESTION)).json()["max_part_chars"] == 8192


@pytest.mark.parametrize("mode", [None, *sorted(OFF_MODES)])
async def test_capture_off_is_not_allowed_without_a_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str | None
) -> None:
    edge = await make_edge(
        tmp_path, monkeypatch, attach=mode is not None, **OFF_MODES.get(mode or "", {})
    )
    response = await edge.post(ROUTE, QUESTION)
    assert response.status_code == 200, response.text
    assert response.json() == NOT_ALLOWED


@pytest.mark.parametrize(
    "question",
    [
        {**QUESTION, "domain_id": h.OTHER_DOMAIN},
        {**QUESTION, "domain_id": "commercial:cust-other:neurosphere:domain:support"},
        {**QUESTION, "domain_id": "not a domain"},
        {**QUESTION, "domain_id": ""},
        {**QUESTION, "source_id": h.OTHER_SOURCE},  # the caller's own, but not in the policy
    ],
)
async def test_every_uncovered_question_gets_the_same_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, question: dict[str, Any]
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    response = await edge.post(ROUTE, question)
    assert response.status_code == 200, response.text
    assert response.json() == NOT_ALLOWED


async def test_a_policy_of_another_customer_is_not_allowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A foreign policy that names this producer's source id, asked for by its own domain."""
    foreign = "commercial:cust-other:neurosphere:domain:support"
    edge = await make_edge(
        tmp_path,
        monkeypatch,
        policies=[
            h.policy_doc(),
            h.policy_doc(capture_policy_id="foreign", customer_id="cust-other", domain_id=foreign),
        ],
    )
    response = await edge.post(ROUTE, {**QUESTION, "domain_id": foreign})
    assert response.json() == NOT_ALLOWED
    assert (await edge.post(ROUTE, QUESTION)).json()["allowed"] is True


@pytest.mark.parametrize("reverse", [False, True])
async def test_the_answer_is_for_the_policy_that_would_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reverse: bool
) -> None:
    policies = [
        h.policy_doc(capture_policy_id="a-suspended", version=7, state="suspended"),
        h.policy_doc(capture_policy_id="b-first", version=8),
        h.policy_doc(capture_policy_id="c-second", version=9),
    ]
    edge = await make_edge(tmp_path, monkeypatch, policies=policies[::-1] if reverse else policies)
    assert edge.capture is not None
    decision = edge.capture.matcher.match(h.SOURCE, h.DOMAIN, "evt-any")
    assert decision is not None
    answer = (await edge.post(ROUTE, QUESTION)).json()
    assert answer["capture_policy_version"] == decision.capture_policy_version == 8


@pytest.mark.parametrize("question", [{"domain_id": h.DOMAIN}, {**QUESTION, "source_id": "x"}])
async def test_a_source_that_is_absent_or_not_the_callers_is_403(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, question: dict[str, Any]
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)  # the producer has two sources
    response = await edge.post(ROUTE, question)
    assert response.status_code == 403
    assert response.json()["reason"] == "claim_mismatch"


async def test_the_only_source_of_a_producer_may_be_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(
        tmp_path, monkeypatch, registration={"sources": {h.SOURCE: "application"}}
    )
    assert (await edge.post(ROUTE, {"domain_id": h.DOMAIN})).json()["allowed"] is True


@pytest.mark.parametrize(
    "question",
    [
        [],
        {},
        {"source_id": h.SOURCE},
        {**QUESTION, "domain_id": 7},
        {**QUESTION, "source_id": 7},
        {**QUESTION, "other": 1},
    ],
)
async def test_a_malformed_question_is_an_invalid_envelope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, question: Any
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    response = await edge.post(ROUTE, question)
    assert response.status_code == 422
    assert response.json()["reason"] == "invalid_envelope"


async def test_media_type_and_size_cap_apply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    wrong_type = await edge.post(ROUTE, QUESTION, content_type="text/plain")
    monkeypatch.setattr(
        edge.service, "settings", edge.service.settings.model_copy(update={"max_body_bytes": 8})
    )
    too_large = await edge.post(ROUTE, QUESTION)
    assert wrong_type.json()["reason"] == "unsupported_media_type"
    assert too_large.json()["reason"] == "body_too_large"
