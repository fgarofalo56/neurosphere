"""PRP-114 criteria 4, 5 and 6, and the scope gotchas:

* the per-request decision scope (and the lookup and audit scopes) hold no permission at all,
  so none of them can authorize any route, and none is left on ``request.state``;
* the decision rate limit and the ingest rate limit are separate buckets, both ways;
* ``govpolicy.decide`` and ``govpolicy.sdk_fail_open_reported`` records are content-free;
* the SDK guard, pointed at the real route on in-memory twins, gets the server's answer, fails
  open when the component is off, and reports its fail-open count to the status counters.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from decide_api_harness import (  # pyright: ignore[reportMissingImports]
    AGENT,
    ASSET,
    CONTROL,
    CUSTOMER,
    FINANCE,
    PRODUCER,
    SUPPORT,
    body,
    build_world,
    edge,
)
from neurosphere_agent import guard
from neurosphere_api.governance.decide.locate import AgentFacts
from neurosphere_api.governance.decide.scope import (
    decision_scope_for,
    lookup_scope,
    producer_audit_scope,
)
from neurosphere_api.ingest import IngestSettings
from neurosphere_api.ingest.auth import ProducerRegistration, hash_secret
from neurosphere_core.auth.scope import Permission
from neurosphere_core.auth.scope.permissions import permits, permits_customer_wide
from neurosphere_core.scope import IdentityScope

pytestmark = pytest.mark.anyio

NOW = datetime(2027, 1, 15, 9, 0, tzinfo=UTC)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _scopes() -> list[IdentityScope]:
    registration = ProducerRegistration(
        producer_id=PRODUCER,
        secret_sha256=hash_secret("synthetic-only"),
        customer_id=CUSTOMER,
        cloud="commercial",
        sources={"src-support": "application"},
    )
    facts = AgentFacts(AGENT, "commercial", CUSTOMER, SUPPORT, "src-support", "active")
    return [
        decision_scope_for(registration, facts),
        lookup_scope("commercial", CUSTOMER, (SUPPORT, FINANCE, CONTROL)),
        producer_audit_scope("commercial", CUSTOMER, PRODUCER),
    ]


def test_internal_scopes_hold_no_permission_anywhere() -> None:
    for scope in _scopes():
        for permission in Permission:
            assert not permits_customer_wide(scope, permission, now=NOW)
            for domain in (SUPPORT, FINANCE, CONTROL):
                assert not permits(scope, permission, now=NOW, domain_id=domain)


def test_decision_scope_covers_the_agent_domain_and_control_only() -> None:
    scope = _scopes()[0]
    assert set(scope.allowed_domains) == {SUPPORT, CONTROL}


async def test_no_scope_is_left_on_request_state() -> None:
    world = await build_world()
    e = edge(world)
    seen: list[dict[str, Any]] = []

    @e.client.app.middleware("http")  # type: ignore[union-attr]
    async def capture(request: Any, call_next: Any) -> Any:
        response = await call_next(request)
        seen.append(dict(vars(request.state)["_state"]))
        return response

    assert e.post(body()).status_code == 200
    assert seen, "the middleware did not run"
    for state in seen:
        assert not any(isinstance(v, IdentityScope) for v in state.values()), state.keys()


async def test_decide_bucket_does_not_spend_the_ingest_budget() -> None:
    world = await build_world(rate_per_minute=1)
    e = edge(world, ingest=IngestSettings(rate_limit_rps=0.001, rate_limit_burst=1))
    assert e.post(body()).status_code == 200
    assert e.post(body()).status_code == 429
    events = e.client.post(
        "/api/v1/ingest/events",
        content=b"{}",
        headers={"Content-Type": "application/json", **e.auth[PRODUCER]},
    )
    assert events.status_code != 429, "the decision calls spent the ingest token"


async def test_ingest_bucket_does_not_spend_the_decide_budget() -> None:
    world = await build_world(rate_per_minute=600)
    e = edge(world, ingest=IngestSettings(rate_limit_rps=0.001, rate_limit_burst=1))
    headers = {"Content-Type": "application/json", **e.auth[PRODUCER]}
    e.client.post("/api/v1/ingest/events", content=b"{}", headers=headers)
    spent = e.client.post("/api/v1/ingest/events", content=b"{}", headers=headers)
    assert spent.status_code == 429
    assert e.post(body()).status_code == 200


async def test_audit_records_are_content_free() -> None:
    world = await build_world()
    world.set_mode("enforce")
    e = edge(world)
    request = body(
        model={"model_name": "planted-model-44", "model_version": None, "deployment_id": None},
        data_asset_ids=[ASSET],
        environment="production",
    )
    assert e.post(request, **{"X-NS-Guard-Fail-Open": "2"}).json()["effect"] == "deny"
    records = await world.records()
    assert {r.operation for r in records} == {
        "govpolicy.decide",
        "govpolicy.sdk_fail_open_reported",
    }
    raw = json.dumps([r.model_dump(mode="json") for r in records])
    for planted in ("planted-model-44", ASSET, "production", "gpt-4o", "Support governance"):
        assert planted not in raw, planted


class Bridge:
    """An httpx transport handing each guard request to one app's TestClient (switchable)."""

    def __init__(self, target: Any) -> None:
        self.target = target

    def transport(self) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            answer = self.target.client.post(
                request.url.path, content=request.content, headers=dict(request.headers)
            )
            return httpx.Response(
                answer.status_code, headers=answer.headers, content=answer.content
            )

        return httpx.MockTransport(handle)


@pytest.fixture
def _no_guard() -> Any:
    guard.reset_guard()
    yield
    guard.reset_guard()


def _install(bridge: Bridge, token: str) -> guard.Guard:
    return guard.configure_guard(
        guard.GuardOptions(agent_id=AGENT),
        base_url="https://edge.example.test",
        token=token,
        transport=bridge.transport(),
    )


async def test_guard_end_to_end_gets_the_server_answer(_no_guard: Any) -> None:
    world = await build_world()
    world.set_mode("enforce")
    e = edge(world)
    _install(Bridge(e), e.auth[PRODUCER]["Authorization"].removeprefix("Bearer "))
    decision = guard.check_model("gpt-5")
    assert decision.effect == "deny" and not decision.fail_open
    assert [m.policy_id for m in decision.matches] == ["support-models"]
    assert guard.check_model("gpt-4o").effect == "allow"


async def test_guard_fails_open_when_the_component_is_off_then_reports(_no_guard: Any) -> None:
    world = await build_world()
    e = edge(world)
    token = e.auth[PRODUCER]["Authorization"].removeprefix("Bearer ")
    bridge = Bridge(e)
    g = _install(bridge, token)
    service = e.client.app.state.governance_decide  # type: ignore[union-attr]
    e.client.app.state.governance_decide = None  # type: ignore[union-attr]  # component off
    first = guard.check_model("gpt-5")
    assert (first.effect, first.fail_open) == ("allow", True)
    assert g.stats()["fail_open_pending_report"] == 1

    e.client.app.state.governance_decide = service  # type: ignore[union-attr]  # back on
    assert guard.check_model("gpt-5").fail_open is False
    row = world.counters.for_customer("commercial", CUSTOMER)[0]
    assert row.fail_open_reported == 1
    assert g.stats()["fail_open_pending_report"] == 0
