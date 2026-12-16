"""PRP-111 criterion 8: the capture-scope answer leaks no policy internals.

The answer has exactly five keys. Every refusal (no policy, another domain, a policy that is not
approved, a gateway source in Government, capture off) is the same bytes, and no answer names
the policy id, its display name, a dictionary, the detector set, the redaction settings, the
approval ids or another source.

Sampling is per interaction, while a scope answer is per source and domain, so a policy that
samples almost nothing still answers ``allowed`` (pinned in ``capture_sources_edge``). What must
not leak is that it samples: its answer equals that of a policy that captures everything, and a
sampled-out interaction gets the same content-route answer as one with no policy at all.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

import pytest

from . import source_rig as r

KEYS: Final = {"allowed", "parts", "max_part_chars", "capture_policy_version", "cache_ttl_seconds"}
NOT_ALLOWED: Final = {
    "allowed": False,
    "parts": [],
    "max_part_chars": 0,
    "capture_policy_version": None,
    "cache_ttl_seconds": 60,
}
DICTIONARY: Final = "dict-sources-internal"
DISPLAY: Final = "Internal capture policy marker"
INTENT: Final = "0f1e2d3c-4b5a-4968-8778-695a4b3c2d1e"
AUDIT: Final = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"


def _internal_policy(**overrides: Any) -> dict[str, Any]:
    return r.policy_doc(
        **{
            "display_name": DISPLAY,
            "source_ids": [r.SOURCE, r.OTHER_SOURCE],
            "customer_dictionary_ids": [DICTIONARY],
            "kept_categories": ["payment_card"],
            "redaction_mode": "redact_listed",
            "approved_intent_id": INTENT,
            "approved_audit_id": AUDIT,
            **overrides,
        }
    )


def _internals(edge: r.Edge) -> list[str]:
    """Strings that would only be in an answer if it disclosed policy internals."""
    return [
        r.POLICY_ID,
        DISPLAY,
        DICTIONARY,
        INTENT,
        AUDIT,
        r.OTHER_SOURCE,
        "payment_card",
        "redact_listed",
        "redact_all_detections",
        "ns-detectors",
        "interaction_default",
        "sampling",
        "rate",
        "max_per_minute",
        "retention",
        "reason",
        edge.domain,
    ]


async def _ask(edge: r.Edge, domain: str | None = None) -> tuple[int, str]:
    question = {"domain_id": domain or edge.domain, "source_id": r.SOURCE}
    response = await edge.post("/capture-scope", question)
    return response.status_code, response.text


REFUSALS: Final = ("no_policy", "other_domain", "not_approved", "government_gateway", "capture_off")


async def _refusal(
    case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[r.Edge, str]:
    if case == "no_policy":
        return await r.make_edge(tmp_path, monkeypatch, policies=[]), ""
    if case == "other_domain":
        return await r.make_edge(
            tmp_path, monkeypatch, policies=[_internal_policy()]
        ), r.OTHER_DOMAIN
    if case == "not_approved":
        policy = _internal_policy(state="proposed", approved_audit_id=None)
        return await r.make_edge(tmp_path, monkeypatch, policies=[policy]), ""
    if case == "government_gateway":
        policy = _internal_policy(cloud="government", domain_id=r.domain_of("government"))
        edge = await r.make_edge(
            tmp_path, monkeypatch, kind="gateway", cloud="government", policies=[policy]
        )
        return edge, ""
    edge = await r.make_edge(tmp_path, monkeypatch, capture_on=False, policies=[_internal_policy()])
    return edge, ""


@pytest.mark.parametrize("case", REFUSALS)
async def test_every_refusal_is_the_same_five_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    edge, domain = await _refusal(case, tmp_path, monkeypatch)
    status, text = await _ask(edge, domain or None)
    assert status == 200
    assert json.loads(text) == NOT_ALLOWED
    # Byte-identical to every other refusal: no field order, spacing or extra key tells them apart.
    assert text == json.dumps(NOT_ALLOWED, separators=(",", ":"))
    leaked = [item for item in _internals(edge) if item in text]
    assert leaked == []
    assert edge.publisher.messages == []


@pytest.mark.parametrize("kind", ["application", "gateway"])
async def test_an_allowed_answer_carries_five_keys_and_nothing_internal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    edge = await r.make_edge(tmp_path, monkeypatch, kind=kind, policies=[_internal_policy()])
    status, text = await _ask(edge)
    answer = json.loads(text)
    assert status == 200
    assert set(answer) == KEYS
    assert answer["allowed"] is True
    assert answer["capture_policy_version"] == r.POLICY_VERSION
    assert answer["parts"] == r.POLICY_PARTS
    leaked = [item for item in _internals(edge) if item in text]
    assert leaked == []


async def test_sampling_is_not_disclosed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    everything = await r.make_edge(tmp_path / "a", monkeypatch, policies=[_internal_policy()])
    sparse_policy = _internal_policy(sampling={"rate": 1e-9, "max_per_minute": 1})
    sparse = await r.make_edge(tmp_path / "b", monkeypatch, policies=[sparse_policy])
    assert await _ask(sparse) == await _ask(everything)


async def test_a_sampled_out_interaction_is_answered_as_if_there_were_no_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The content route: ``skipped_no_policy`` for both, nothing stored, the event accepted."""
    sparse_policy = _internal_policy(sampling={"rate": 1e-9, "max_per_minute": 1})
    sampled_out = await r.make_edge(tmp_path / "a", monkeypatch, policies=[sparse_policy])
    no_policy = await r.make_edge(tmp_path / "b", monkeypatch, policies=[])
    issued = r.Issued()
    event_id = f"{r.trace_hex()}:{r.span_hex()}"
    answers: list[str] = []
    for edge in (sampled_out, no_policy):
        pair = r.sdk_shaped_pair(edge, {"prompt": issued.canary()}, event_id=event_id)
        pair["event"]["id"] = "ce-sampled"
        response = await edge.post("/interactions", pair)
        r.assert_accepted(response)
        answers.append(response.text)
        assert edge.documents == []
        assert edge.blobs == {}
    assert answers[0] == answers[1]
    assert json.loads(answers[0])["capture"] == "skipped_no_policy"
    assert sampled_out.snapshot()["skipped_reasons"] == {"not_sampled": 1}
    r.assert_no_leak("\n".join(answers), issued.probes(), "a content-route answer")


async def test_an_sdk_without_a_scope_sends_no_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """End to end through the real SDK: a refusal means zero content bytes on the wire."""
    edge = await r.make_edge(tmp_path, monkeypatch, policies=[])
    issued = r.Issued()
    with r.sdk_session(edge, monkeypatch) as wire:
        outcome = await r.sdk_capture(
            f"{r.trace_hex()}:{r.span_hex()}",
            prompt=issued.canary(),
            response=issued.canary(),
            tool_input=issued.canary(),
        )
    assert outcome.captured is False
    assert outcome.reason == "no_policy"
    assert [path for path, _ in wire.requests] == ["/api/v1/ingest/capture-scope"]
    r.assert_no_leak(edge.wire_text(), issued.probes(), "the SDK wire")
    assert r.sdk_counters()["capture.skipped_no_policy"] == 1
