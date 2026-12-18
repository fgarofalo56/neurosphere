"""PRP-114 item 4: the guard's checks, request shape, cache and answer parsing (fake transport)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from neurosphere_agent import guard
from neurosphere_agent.guard import GuardDenied, GuardOptions, require_allowed
from neurosphere_agent.guard import _core as core
from neurosphere_contracts.policy.v1.policy_decision_request import PolicyDecisionRequest

BASE = "https://edge.example.test"
AGENT = "commercial:synthco:src-app:agent:support-bot"
TOKEN = "prod-app.synthetic-not-a-secret"  # noqa: S105 - fake, test only

Handler = Callable[[httpx.Request], httpx.Response]


def answer(effect: str = "allow", *, ttl: int = 60, **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema_version": "1.2.0",
        "decision_id": "00000006-0000-4000-8000-000000000006",
        "decided_at": "2026-11-15T10:00:00Z",
        "effect": effect,
        "mode": "enforce" if effect == "deny" else "audit",
        "matches": []
        if effect == "allow"
        else [
            {
                "policy_id": "support-governance",
                "policy_version": 2,
                "rule_id": "model-allow",
                "rule_kind": "model_allow_list",
                "effect": effect,
            }
        ],
        "reason_codes": [] if effect == "allow" else ["model_not_allowed"],
        "cache_ttl_seconds": ttl,
        "policy_set_digest": "sha256:" + "ab" * 32,
        "degraded": False,
    }
    body.update(over)
    return body


class Edge:
    """A fake decision API recording every request."""

    def __init__(self, respond: Callable[[httpx.Request], httpx.Response] | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self._respond = respond or (lambda _r: httpx.Response(200, json=answer()))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._respond(request)

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests]


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in ("NS_AGENT_ID", "NS_AGENT_INGEST_URL", "NS_AGENT_INGEST_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv(guard.ENV_FAILURE_MODE, raising=False)
    guard.reset_guard()
    yield
    guard.reset_guard()


def install(edge: Edge, **options: Any) -> guard.Guard:
    opts = GuardOptions(agent_id=AGENT, **options)
    return guard.configure_guard(
        opts, base_url=BASE, token=TOKEN, transport=httpx.MockTransport(edge)
    )


def test_check_model_posts_a_contract_valid_sdk_request() -> None:
    edge = Edge()
    install(edge)
    decision = guard.check_model("gpt-4o", model_version="2024-08-06", request_ref="req-1")
    assert decision.effect == "allow" and decision.advisory is True
    [request] = edge.requests
    assert request.url.path == "/api/v1/governance/decide"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    body = PolicyDecisionRequest.model_validate(json.loads(request.content))
    assert body.model_dump(mode="json")["decision_point"] == "sdk"
    assert body.model_dump(mode="json")["operation"] == "model_call"
    assert body.model is not None and body.model.model_name == "gpt-4o"


@pytest.mark.parametrize(
    ("call", "operation"),
    [
        (lambda: guard.check_tool("commercial:synthco:mcp:tool:lookup"), "tool_invoke"),
        (
            lambda: guard.check_tool(mcp_server_id="commercial:synthco:mcp:mcp_server:crm"),
            "mcp_call",
        ),
        (
            lambda: guard.check_data_access(["commercial:synthco:x:grounding_source:kb"]),
            "data_access",
        ),
    ],
)
def test_every_check_sends_a_valid_request(call: Callable[[], Any], operation: str) -> None:
    edge = Edge()
    install(edge)
    call()
    [body] = edge.bodies()
    parsed = PolicyDecisionRequest.model_validate(body)
    assert parsed.model_dump(mode="json")["operation"] == operation


def test_deny_carries_ids_only_and_require_allowed_raises() -> None:
    edge = Edge(lambda _r: httpx.Response(200, json=answer("deny")))
    install(edge)
    decision = guard.check_model("gpt-5")
    assert decision.effect == "deny" and not decision.allowed
    assert [m.rule_id for m in decision.matches] == ["model-allow"]
    assert decision.reasons == ("model_not_allowed",)
    with pytest.raises(GuardDenied) as caught:
        require_allowed(decision)
    assert caught.value.decision is decision
    assert "model-allow" in str(caught.value)


def test_audit_is_allowed_by_require_allowed() -> None:
    edge = Edge(lambda _r: httpx.Response(200, json=answer("audit")))
    install(edge)
    decision = guard.check_model("gpt-5")
    assert require_allowed(decision) is decision


def test_answers_are_cached_for_their_ttl_ignoring_request_ref() -> None:
    edge = Edge()
    clock = Clock()
    g = guard.Guard(
        GuardOptions(agent_id=AGENT),
        base_url=BASE,
        token=TOKEN,
        transport=httpx.MockTransport(edge),
        clock=clock,
    )
    request = core.build_request("model_call", AGENT, model={"model_name": "m"}, request_ref="a")
    first = g.decide(request)
    again = g.decide({**request, "request_ref": "b"})
    assert len(edge.requests) == 1 and again.cached and not first.cached
    clock.now += 61
    g.decide(request)
    assert len(edge.requests) == 2
    assert g.stats()["cache_hits"] == 1


def test_cache_is_bounded() -> None:
    edge = Edge()
    g = guard.Guard(
        GuardOptions(agent_id=AGENT, cache_size=2),
        base_url=BASE,
        token=TOKEN,
        transport=httpx.MockTransport(edge),
    )
    for name in ("a", "b", "c"):
        g.decide(core.build_request("model_call", AGENT, model={"model_name": name}))
    assert g.stats()["cached_answers"] == 2


def test_zero_ttl_is_not_cached() -> None:
    edge = Edge(lambda _r: httpx.Response(200, json=answer(ttl=0)))
    install(edge)
    guard.check_model("m")
    guard.check_model("m")
    assert len(edge.requests) == 2


def test_agent_id_falls_back_to_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_AGENT_ID", AGENT)
    edge = Edge()
    guard.configure_guard(base_url=BASE, token=TOKEN, transport=httpx.MockTransport(edge))
    guard.check_model("m")
    assert edge.bodies()[0]["agent_id"] == AGENT


def test_stats_count_effects() -> None:
    effects = iter(["allow", "deny", "audit"])
    edge = Edge(lambda _r: httpx.Response(200, json=answer(next(effects), ttl=0)))
    install(edge)
    for _ in range(3):
        guard.check_model("m")
    stats = guard.guard_stats()
    assert (stats["calls"], stats["allow"], stats["deny"], stats["audit"]) == (3, 1, 1, 1)


def test_token_never_appears_in_repr_or_logs(caplog: pytest.LogCaptureFixture) -> None:
    edge = Edge(lambda _r: httpx.Response(503, json={"reason": "capability_unavailable"}))
    g = install(edge)
    guard.check_model("m")
    assert TOKEN not in repr(g.__dict__)
    assert TOKEN not in caplog.text
