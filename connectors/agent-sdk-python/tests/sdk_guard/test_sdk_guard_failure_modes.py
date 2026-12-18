"""PRP-114 item 4: failure modes, the fail-open report and the one-warning-per-outage rule."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from neurosphere_agent import guard
from neurosphere_agent.guard import GuardOptions

BASE = "https://edge.example.test"
AGENT = "commercial:synthco:src-app:agent:support-bot"
TOKEN = "prod-app.synthetic-not-a-secret"  # noqa: S105 - fake, test only

OK_ANSWER: dict[str, Any] = {
    "schema_version": "1.2.0",
    "decision_id": "00000006-0000-4000-8000-000000000006",
    "decided_at": "2026-11-15T10:00:00Z",
    "effect": "allow",
    "mode": "audit",
    "matches": [],
    "reason_codes": [],
    "cache_ttl_seconds": 0,
    "policy_set_digest": "sha256:" + "ab" * 32,
    "degraded": False,
}


class Script:
    """Answers from a list of steps: an ``httpx.Response`` factory or an exception to raise."""

    def __init__(self, *steps: Callable[[httpx.Request], httpx.Response] | Exception) -> None:
        self.steps = list(steps)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(step, Exception):
            raise step
        return step(request)


def ok(**headers: str) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _r: httpx.Response(200, json=OK_ANSWER, headers=headers)


def status(code: int, reason: str = "x") -> Callable[[httpx.Request], httpx.Response]:
    return lambda _r: httpx.Response(code, json={"reason": reason})


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in ("NS_AGENT_ID", "NS_AGENT_INGEST_URL", "NS_AGENT_INGEST_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv(guard.ENV_FAILURE_MODE, raising=False)
    guard.reset_guard()
    yield
    guard.reset_guard()


def install(script: Script, **options: Any) -> guard.Guard:
    return guard.configure_guard(
        GuardOptions(agent_id=AGENT, **options),
        base_url=BASE,
        token=TOKEN,
        transport=httpx.MockTransport(script),
    )


FAILURES = [
    pytest.param(httpx.ReadTimeout("slow"), "guard_timeout", id="timeout"),
    pytest.param(httpx.ConnectError("down"), "guard_unreachable", id="network"),
    pytest.param(status(500), "guard_server_error", id="5xx"),
    pytest.param(status(503, "capability_unavailable"), "guard_server_error", id="503"),
    pytest.param(status(429, "rate_limited"), "rate_limited", id="429"),
]


@pytest.mark.parametrize(("failure", "reason"), FAILURES)
def test_default_mode_fails_open_and_counts(failure: Any, reason: str) -> None:
    install(Script(failure))
    decision = guard.check_model("m")
    assert (decision.effect, decision.fail_open, decision.degraded) == ("allow", True, True)
    assert decision.reasons == (reason,)
    assert decision.advisory is True
    assert guard.guard_stats()["fail_open"] == 1


@pytest.mark.parametrize(("failure", "reason"), FAILURES)
def test_fail_closed_denies_with_guard_unavailable(failure: Any, reason: str) -> None:
    install(Script(failure), failure_mode="fail_closed")
    decision = guard.check_model("m")
    assert (decision.effect, decision.fail_open) == ("deny", False)
    assert decision.reasons[0] == "guard_unavailable"
    assert guard.guard_stats()["fail_closed"] == 1


def test_environment_selects_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(guard.ENV_FAILURE_MODE, "fail_closed")
    install(Script(status(500)))
    assert guard.check_model("m").effect == "deny"


def test_server_header_applies_only_when_the_app_set_nothing() -> None:
    script = Script(ok(**{"X-NS-Guard-Failure-Mode": "fail_closed"}), status(500))
    g = install(script)
    guard.check_model("a")
    assert g.failure_mode() == "fail_closed"
    assert guard.check_model("b").effect == "deny"

    script = Script(ok(**{"X-NS-Guard-Failure-Mode": "fail_closed"}), status(500))
    g = install(script, failure_mode="fail_open")
    guard.check_model("a")
    assert g.failure_mode() == "fail_open"
    assert guard.check_model("b").effect == "allow"


def test_fail_open_count_is_reported_on_the_next_success_then_reset() -> None:
    script = Script(status(500), status(500), status(500), ok())
    install(script)
    for name in ("a", "b", "c"):
        assert guard.check_model(name).fail_open
    assert guard.guard_stats()["fail_open_pending_report"] == 3
    assert guard.check_model("d").effect == "allow"
    assert script.requests[-1].headers["X-NS-Guard-Fail-Open"] == "3"
    assert guard.guard_stats()["fail_open_pending_report"] == 0
    guard.check_model("e")
    assert "X-NS-Guard-Fail-Open" not in script.requests[-1].headers


def test_one_warning_per_outage(caplog: pytest.LogCaptureFixture) -> None:
    script = Script(status(500), status(500), ok(), status(500), ok())
    install(script)
    with caplog.at_level(logging.WARNING, logger="neurosphere_agent.guard"):
        for name in ("a", "b", "c", "d", "e"):
            guard.check_model(name)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 2
    assert guard.guard_stats()["outages"] == 2


def test_unconfigured_guard_answers_from_its_failure_mode() -> None:
    guard.configure_guard(GuardOptions(agent_id=AGENT))  # no URL, no token
    decision = guard.check_model("m")
    assert (decision.effect, decision.fail_open) == ("allow", True)
    assert decision.reasons == ("guard_not_configured",)


def test_missing_agent_id_answers_from_its_failure_mode() -> None:
    guard.configure_guard(base_url=BASE, token=TOKEN, transport=httpx.MockTransport(ok()))
    assert guard.check_model("m").reasons == ("guard_not_configured",)


def test_invalid_arguments_never_raise() -> None:
    script = Script(ok())
    install(script)
    too_many = [f"commercial:synthco:x:grounding_source:s{i}" for i in range(21)]
    assert guard.check_data_access(too_many).reasons == ("guard_request_invalid",)
    assert guard.check_data_access([], access="delete").effect == "allow"
    assert script.requests == []
    assert guard.guard_stats()["fail_open_pending_report"] == 0


def test_malformed_answer_fails_open() -> None:
    install(Script(lambda _r: httpx.Response(200, content=b"not json")))
    assert guard.check_model("m").reasons == ("guard_answer_malformed",)
    install(Script(lambda _r: httpx.Response(200, json={**OK_ANSWER, "effect": "maybe"})))
    assert guard.check_model("m").reasons == ("guard_answer_malformed",)


def test_unexpected_error_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    g = install(Script(ok()))

    def broken(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("bug")

    monkeypatch.setattr(g, "_decide", broken)
    decision = guard.check_model("m")
    assert decision.effect == "allow" and decision.fail_open


def test_request_body_is_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    install(Script(status(500)))
    with caplog.at_level(logging.DEBUG, logger="neurosphere_agent.guard"):
        guard.check_model("planted-model-name-77")
    assert "planted-model-name-77" not in caplog.text
    assert all("planted" not in json.dumps(r.__dict__, default=str) for r in caplog.records)
