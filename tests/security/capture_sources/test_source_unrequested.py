"""PRP-111 criterion 1: content nobody asked for is dropped at the edge, for every source.

Content sent with no policy, a part the policy leaves out, a ``payload_ref`` claimed by the
producer and content for another tenant's domain. In each case the telemetry event is still
accepted, nothing unrequested is stored, and the content never reaches a hub message or an answer.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

import pytest

from . import source_rig as r

FOREIGN_CUSTOMER: Final = "cust-sources-foreign"
FOREIGN_DOMAIN: Final = r.domain_of(customer=FOREIGN_CUSTOMER)


def _assert_clean(edge: r.Edge, issued: r.Issued) -> None:
    for raw in edge.published:
        r.assert_no_leak(raw.decode(), issued.probes(), "a published hub message")
    r.assert_no_leak("\n".join(edge.responses), issued.probes(), "an HTTP answer")


async def _send(source: str, edge: r.Edge, texts: dict[str, str], **kwargs: Any) -> Any:
    """One interaction from ``source`` as raw HTTP (the SDK shape is posted without asking)."""
    if source == "otlp_tool":
        span = r.tool_span(texts.get("tool_input"), texts.get("tool_output"))
        domain = kwargs.get("domain", edge.domain)
        response = await edge.post("/otlp/traces", r.traces_doc([span], domain=domain))
    elif source == "gateway":
        response = await edge.post("/interactions", r.gateway_pair(edge, texts, **kwargs))
    else:
        response = await edge.post("/interactions", r.sdk_shaped_pair(edge, texts, **kwargs))
    r.assert_accepted(response)
    return response.json()


def _all_texts(issued: r.Issued) -> dict[str, str]:
    return {
        "prompt": f"ask {issued.canary()}",
        "response": f"answer {issued.canary()}",
        "tool_input": json.dumps({"q": issued.canary()}),
        "tool_output": json.dumps({"rows": [issued.canary()]}),
    }


@pytest.mark.parametrize("source", r.SOURCES)
async def test_content_without_a_policy_is_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    edge = await r.make_edge(tmp_path, monkeypatch, kind=r.SOURCE_KIND[source], policies=[])
    issued = r.Issued()
    answer = await _send(source, edge, _all_texts(issued))
    if source != "otlp_tool":
        assert answer["capture"] == "skipped_no_policy"
    assert edge.documents == []
    assert edge.blobs == {}
    assert edge.audit.drafts == []
    _assert_clean(edge, issued)


#: Per source: what the policy allows, and the parts sent that it does not.
EXCLUDED: Final = {
    "sdk": (["prompt"], ["tool_input", "tool_output", "response"]),
    "otlp_tool": (["prompt", "tool_output"], ["tool_input"]),
    "gateway": (["prompt"], ["response"]),
}


@pytest.mark.parametrize("source", r.SOURCES)
async def test_a_part_the_policy_excludes_is_never_stored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    allowed, excluded = EXCLUDED[source]
    edge = await r.make_edge(
        tmp_path, monkeypatch, kind=r.SOURCE_KIND[source], policies=[r.policy_doc(parts=allowed)]
    )
    kept = r.Issued()
    dropped = r.Issued()
    texts = {
        part: f"{part} {kept.canary()}"
        for part in allowed
        if part != "prompt" or source != "otlp_tool"
    }
    texts |= {part: f"{part} {dropped.canary()}" for part in excluded}

    await _send(source, edge, texts)

    stored = await edge.stored_contents()
    assert len(stored) == 1
    parts = [p["part"] for p in json.loads(stored[0])["parts"]]
    assert parts == [p for p in r.POLICY_PARTS if p in texts and p in allowed]
    assert all(value in stored[0] for value in kept.values)  # non-vacuity: the allowed part is kept
    r.assert_no_leak(stored[0], dropped.probes(), "stored content")
    _assert_clean(edge, kept)
    _assert_clean(edge, dropped)


@pytest.mark.parametrize("source", r.SOURCES)
async def test_only_excluded_parts_store_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    allowed, excluded = EXCLUDED[source]
    edge = await r.make_edge(
        tmp_path, monkeypatch, kind=r.SOURCE_KIND[source], policies=[r.policy_doc(parts=allowed)]
    )
    issued = r.Issued()
    answer = await _send(source, edge, {part: issued.canary() for part in excluded})
    if source != "otlp_tool":
        assert answer["capture"] == "dropped"
    assert edge.documents == []
    assert edge.blobs == {}
    _assert_clean(edge, issued)


@pytest.mark.parametrize("route", ["sdk", "gateway", "events"])
async def test_a_producer_supplied_payload_ref_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    """Only the pipeline sets ``payload_ref``: a claimed one is removed and counted, with
    capture ON (the pipeline then sets its own) and with no policy (none at all)."""
    for name, policies in (("on", None), ("none", [])):
        edge = await r.make_edge(
            tmp_path / name,
            monkeypatch,
            kind=r.SOURCE_KIND.get(route, "application"),
            policies=policies,
        )
        issued = r.Issued()
        forged = {"pointer": "interaction:" + issued.canary(), "redaction_state": "redacted"}
        texts = {"prompt": f"ask {issued.canary()}"}
        if route == "events":
            data = r.telemetry_data(
                "evt-forged", cloud=edge.cloud, domain=edge.domain, payload_ref=forged
            )
            response = await edge.post("/events", r.cloudevent(data), content_type=r.STRUCTURED)
        else:
            pair = (r.gateway_pair if route == "gateway" else r.sdk_shaped_pair)(edge, texts)
            pair["event"]["data"]["payload_ref"] = forged
            response = await edge.post("/interactions", pair)
        r.assert_accepted(response)
        assert response.json()["dropped_fields"] == {"payload_ref": 1}
        (message,) = edge.messages
        ref = message.data["payload_ref"]
        if name == "on" and route != "events":
            assert ref is not None
            assert ref["pointer"] != forged["pointer"]
            assert len(edge.documents) == 1
        else:
            assert ref is None
            assert edge.documents == []
        r.assert_no_leak(message.to_bytes().decode(), issued.probes(), "a published hub message")


@pytest.mark.parametrize("source", r.SOURCES)
async def test_content_for_another_tenants_domain_is_never_stored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    """A policy of another customer names this producer's source and its own domain; content
    this producer sends for that domain is not captured under it (nor under any)."""
    foreign = r.policy_doc(
        capture_policy_id="foreign-capture", customer_id=FOREIGN_CUSTOMER, domain_id=FOREIGN_DOMAIN
    )
    edge = await r.make_edge(
        tmp_path, monkeypatch, kind=r.SOURCE_KIND[source], policies=[r.policy_doc(), foreign]
    )
    issued = r.Issued()
    answer = await _send(source, edge, _all_texts(issued), domain=FOREIGN_DOMAIN)
    if source != "otlp_tool":
        assert answer["capture"] in {"skipped_no_policy", "dropped"}
    assert edge.documents == []
    assert edge.blobs == {}
    assert edge.audit.drafts == []
    _assert_clean(edge, issued)
    # The scope answer for that domain is a refusal too.
    scope = await edge.post("/capture-scope", {"domain_id": FOREIGN_DOMAIN, "source_id": r.SOURCE})
    assert scope.json()["allowed"] is False
