"""PRP-71 item 6: the demo check logic (``sbx_demo_check.py``) against a fake client.

No network, no Docker, no stack: every API answer is canned. The route -> calls map is the real
one (``manifest_calls.py``), loaded the way the check loads it.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts" / "sandbox"
TOKEN = "tok-SENTINEL-do-not-print-0123456789"
DOMAIN = "commercial:synthco:finance"


def _load() -> ModuleType:
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(
        "sbx_demo_check_under_test", SCRIPTS / "sbx_demo_check.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check = _load()
CONTROL = check.customer_control_domain("commercial", "synthco")
calls_module = check.load_calls()
ApiCall = calls_module.ApiCall


class FakeClient:
    """Answers by path (query ignored). Unknown paths are 404."""

    def __init__(self, answers: dict[str, Any] | None = None) -> None:
        self.answers: dict[str, Any] = {
            "/api/v1/me/domains": {"items": [{"domain_id": DOMAIN}, {"domain_id": CONTROL}]},
        }
        self.answers.update(answers or {})
        self.paths: list[str] = []

    def get(
        self, path: str, query: Sequence[tuple[str, str]] = (), persona: str | None = None
    ) -> Any:
        self.paths.append(path)
        answer = self.answers.get(path)
        if answer is None:
            return check.Reply(404, {"reason": "not_found"})
        if isinstance(answer, check.Reply):
            return answer
        return check.Reply(200, answer)


COST = "/api/v1/dashboards/domains/{domain}/cost"
COST_PATH = COST.replace("{domain}", DOMAIN)
CALLS = {"/page": (ApiCall(COST, non_empty="series"),)}


def _routes(
    answers: dict[str, Any],
    allow: dict[str, Any] | None = None,
    routes: Sequence[str] = ("/page",),
) -> dict[str, Any]:
    client = FakeClient(answers)
    domains = check.discover_domains(client)
    results = check.check_routes(client, routes, CALLS, domains, allow or {})
    return {r.route: r for r in results}


def test_a_route_with_data_passes() -> None:
    result = _routes({COST_PATH: {"series": [1]}})["/page"]
    assert (result.state, result.ok) == (check.DATA, True)


def test_the_control_domain_is_not_asked_for_data() -> None:
    client = FakeClient({COST_PATH: {"series": [1]}})
    check.check_routes(client, ["/page"], CALLS, check.discover_domains(client), {})
    assert all(CONTROL not in p for p in client.paths)


def test_an_unexplained_empty_route_fails() -> None:
    result = _routes({COST_PATH: {"series": []}})["/page"]
    assert (result.state, result.ok) == (check.EMPTY, False)


def test_an_allow_listed_empty_route_passes_and_shows_its_reason() -> None:
    allow = {"/page": check.AllowedEmpty("no cost rows by design", "PRP-99")}
    result = _routes({COST_PATH: {"series": []}}, allow)["/page"]
    assert (result.state, result.ok) == (check.ALLOWED_EMPTY, True)
    report = check.Report(routes=[result])
    text = check.render(report)
    assert "no cost rows by design" in text
    assert "PRP-99" in text


def test_an_allow_listed_route_that_has_data_fails() -> None:
    allow = {"/page": check.AllowedEmpty("was empty", "PRP-99")}
    result = _routes({COST_PATH: {"series": [1]}}, allow)["/page"]
    assert (result.state, result.ok) == (check.STALE_ALLOW, False)


def test_an_allow_list_entry_naming_no_route_fails() -> None:
    allow = {"/gone": check.AllowedEmpty("was empty", "PRP-99")}
    results = _routes({COST_PATH: {"series": [1]}}, allow)
    assert results["/gone"].state == check.STALE_ALLOW


def test_an_unmapped_route_fails() -> None:
    results = _routes({COST_PATH: {"series": [1]}}, routes=("/page", "/brand-new"))
    assert (results["/brand-new"].state, results["/brand-new"].ok) == (check.UNMAPPED, False)


def test_a_non_200_route_fails_with_the_status() -> None:
    result = _routes({COST_PATH: check.Reply(500, {"reason": "boom"})})["/page"]
    assert result.state == check.ERROR
    assert "500" in result.detail


def test_a_listed_non_200_is_an_expected_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """The mechanism stays, though the table is empty since issue 560 (the forecast is a 200)."""
    key = "/api/v1/finops/domains/{domain}/forecast?history_days=30&horizon_days=30&currency=USD"
    monkeypatch.setattr(check, "EXPECTED_STATUS", {key: 409})
    path = key.split("?")[0].replace("{domain}", DOMAIN)
    call = ApiCall(
        "/api/v1/finops/domains/{domain}/forecast",
        (
            ("history_days", "30"),
            ("horizon_days", "30"),
            ("currency", "USD"),
        ),
        non_empty="series",
    )
    client = FakeClient({path: check.Reply(409, {"reason": "price_version_unresolved"})})
    results = check.check_routes(
        client, ["/f"], {"/f": (call,)}, check.discover_domains(client), {}
    )
    assert results[0].state == check.SERVED


def test_every_manifest_route_is_mapped() -> None:
    manifest = check.load_manifest_routes()
    assert sorted(set(manifest) - set(calls_module.MANIFEST_CALLS)) == []


def test_expected_status_matches_the_real_stack_suite() -> None:
    source = (ROOT / "tests/integration/real_stack/test_manifest_routes.py").read_text("utf-8")
    for node in ast.parse(source).body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "EXPECTED_STATUS"
            and node.value is not None
        ):
            literal = ast.literal_eval(node.value)
            assert {k: v[0] for k, v in literal.items()} == check.EXPECTED_STATUS
            return
    pytest.fail("EXPECTED_STATUS not found in test_manifest_routes.py")


# -- allow-list ledger -----------------------------------------------------------------------


def test_every_allow_list_entry_has_a_reason_and_an_owning_prp() -> None:
    for route, entry in check.demo_expected_empty.items():
        assert route.startswith("/"), route
        assert len(entry.reason.strip()) >= 10, route
        assert re.fullmatch(r"PRP-\d+", entry.owner_prp), route


# -- features and copilot --------------------------------------------------------------------


def _status(**states: str) -> dict[str, Any]:
    names = {
        "admin_producers": "ok",
        "mcp_server": "ok",
        "scan": "ok",
        "copilot": "disabled",
        "agent_matcher": "ok",
    }
    names.update(states)
    return {
        "ready": True,
        "components": [{"name": n, "state": s} for n, s in names.items()],
        "probes": {},
        "stored_settings": {"status": "loaded", "reason": None, "invalid_keys": []},
    }


def _features(
    status: dict[str, Any] | None = None,
    mode: str = "disabled",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    answers: dict[str, Any] = {
        check.STATUS_PATH: _status() if status is None else status,
        check.LIFECYCLE_PATH: {"mode": "dry_run", "policy_status": "set"},
        check.COPILOT_PATH: check.Reply(503, {"reason": "copilot_unconfigured"}),
    }
    answers.update(extra or {})
    return {f.name: f for f in check.check_features(FakeClient(answers), mode)}


def test_a_fully_enabled_demo_passes_the_feature_check() -> None:
    features = _features()
    assert all(f.ok for f in features.values()), features
    assert features["lifecycle"].state == check.ENABLED


@pytest.mark.parametrize(
    ("override", "feature"),
    [
        ({"admin_producers": "disabled"}, "producer_store"),
        ({"mcp_server": "disabled"}, "mcp_server"),
        ({"scan": "disabled"}, "scan"),
        ({"scan": "failed"}, "scan"),
    ],
)
def test_a_disabled_component_feature_fails(override: dict[str, str], feature: str) -> None:
    features = _features(_status(**override))
    assert (features[feature].state, features[feature].ok) == (check.DISABLED, False)


def test_unconfigured_lifecycle_fails() -> None:
    answers = {
        check.STATUS_PATH: _status(),
        check.LIFECYCLE_PATH: check.Reply(503, {"reason": "lifecycle_unconfigured"}),
        check.COPILOT_PATH: check.Reply(503, {"reason": "copilot_unconfigured"}),
    }
    result = {f.name: f for f in check.check_features(FakeClient(answers), "disabled")}
    assert (result["lifecycle"].state, result["lifecycle"].ok) == (check.DISABLED, False)


def test_lifecycle_in_execute_mode_is_unexpected() -> None:
    features = _features(extra={check.LIFECYCLE_PATH: {"mode": "execute"}})
    assert not features["lifecycle"].ok


def test_unloaded_stored_settings_fail() -> None:
    status = _status()
    status["stored_settings"] = {"status": "unconfigured", "reason": "x", "invalid_keys": []}
    assert not _features(status)["stored_settings"].ok


def test_unreported_features_are_listed_not_guessed() -> None:
    features = _features()
    for name in ("detector_archive_source", "connector_roles"):
        assert features[name].state == check.NOT_REPORTED
        assert features[name].ok


def test_copilot_switched_off_by_the_operator_is_open_not_failed() -> None:
    copilot = _features()["copilot"]
    assert copilot.state == check.SWITCHED_OFF
    assert copilot.ok  # neither a pass nor a failure
    assert "switched_off" in check.render(check.Report(features=[copilot]))


class AskingClient(FakeClient):
    """A FakeClient that can also post the demo question (the real client's ``ask_copilot``)."""

    def __init__(self, answers: dict[str, Any], events: list[str], status: int = 200) -> None:
        super().__init__(answers)
        self.events = events
        self.status = status
        self.asked: list[str] = []

    def ask_copilot(self, question: str) -> Any:
        self.asked.append(question)
        return check.Reply(self.status, {"events": [{"event": e, "data": {}} for e in self.events]})


def _recorded(
    status: Any, events: list[str] | None = None, http_status: int = 200, asking: bool = True
) -> tuple[Any, Any]:
    answers = {check.STATUS_PATH: _status(copilot="ok"), check.COPILOT_STATUS_PATH: status}
    answers[check.LIFECYCLE_PATH] = {"mode": "dry_run"}
    client = AskingClient(answers, events or [], http_status) if asking else FakeClient(answers)
    found = {f.name: f for f in check.check_features(client, "recorded")}
    return found["copilot"], client


READY = {"state": "ready", "reason_code": None, "synthetic": True}


def test_recorded_copilot_passes_on_ready_synthetic_and_a_cited_done() -> None:
    copilot, client = _recorded(READY, ["context", "progress", "token", "citation", "done"])
    assert (copilot.state, copilot.ok) == (check.ENABLED, True)
    assert client.asked == [check.DEMO_QUESTION]
    assert "1 citation" in copilot.detail


@pytest.mark.parametrize(
    "status",
    [
        {"state": "disabled", "reason_code": "x", "synthetic": False},
        {"state": "ready", "reason_code": None, "synthetic": False},
        check.Reply(503, {"reason": "copilot_unconfigured"}),
    ],
)
def test_recorded_copilot_fails_unless_ready_and_synthetic(status: Any) -> None:
    copilot, client = _recorded(status, ["citation", "done"])
    assert (copilot.state, copilot.ok) == (check.DISABLED, False)
    assert client.asked == []  # no question is posted to a copilot that is not ready


@pytest.mark.parametrize(
    "events", [["token", "done"], ["citation", "abstain"], ["citation", "error"], []]
)
def test_recorded_copilot_needs_a_done_terminal_with_a_citation(events: list[str]) -> None:
    copilot, _ = _recorded(READY, events)
    assert (copilot.state, copilot.ok) == (check.UNEXPECTED, False)


@pytest.mark.parametrize("state", ["disabled", "failed", "absent"])
def test_recorded_copilot_fails_without_the_agent_matcher(state: str) -> None:
    """No matcher means no ``recommend_agent``: the summarize-a-ticket question cannot answer."""
    status = _status(copilot="ok", agent_matcher=state)
    if state == "absent":
        status["components"] = [c for c in status["components"] if c["name"] != "agent_matcher"]
    answers = {check.STATUS_PATH: status, check.COPILOT_STATUS_PATH: READY}
    answers[check.LIFECYCLE_PATH] = {"mode": "dry_run"}
    client = AskingClient(answers, ["citation", "done"])
    found = {f.name: f for f in check.check_features(client, "recorded")}
    assert (found["copilot"].state, found["copilot"].ok) == (check.DISABLED, False)
    assert "agent_matcher" in found["copilot"].detail
    assert client.asked == []


def test_recorded_copilot_fails_when_the_question_is_refused() -> None:
    copilot, _ = _recorded(READY, ["citation", "done"], http_status=403)
    assert not copilot.ok


def test_recorded_copilot_without_a_posting_client_is_not_checked() -> None:
    copilot, _ = _recorded(READY, asking=False)
    assert (copilot.state, copilot.ok) == (check.NOT_CHECKED, True)


def test_parse_sse_reads_event_and_data_blocks() -> None:
    body = 'event: citation\ndata: {"record_id":"r"}\n\nevent: done\ndata: {"message_id":"m"}\n\n'
    events = check.parse_sse(body)
    assert [e["event"] for e in events] == ["citation", "done"]
    assert events[0]["data"] == {"record_id": "r"}


def test_copilot_with_the_wrong_disabled_shape_fails() -> None:
    features = _features(extra={check.COPILOT_PATH: check.Reply(200, {"items": []})})
    assert (features["copilot"].state, features["copilot"].ok) == (check.UNEXPECTED, False)


def test_copilot_on_needs_its_component() -> None:
    on = _features(_status(copilot="ok"), mode="approved_endpoint")["copilot"]
    off = _features(_status(copilot="disabled"), mode="approved_endpoint")["copilot"]
    assert on.state == check.ENABLED
    assert off.state == check.DISABLED


def test_an_unreadable_status_route_fails() -> None:
    features = _features(extra={check.STATUS_PATH: check.Reply(403, {"reason": "forbidden"})})
    assert [f.ok for f in features.values()] == [False]


# -- demo-world sanity -----------------------------------------------------------------------

WORLD = check.build_demo_world("commercial")


def _entity(identifier: str) -> dict[str, Any]:
    return {"id": identifier}


def _world_answers(health: dict[str, str] | None = None, drop: str | None = None) -> dict[str, Any]:
    agents = [_entity(a["id"]) for a in WORLD.agents if not a["id"].endswith(f":{drop}")]
    drafts = [_entity(a.agent_id) for a in WORLD.undeclared_agents]
    nodes = [
        {
            "id": i,
            "kind": "agent",
            "metrics": {"health": (health or {}).get(i.rsplit(":", 1)[-1], "ok")},
        }
        for i in (*(a["id"] for a in WORLD.agents), *WORLD.undeclared_agent_ids)
    ]

    return {
        "agents": agents,
        "drafts": drafts,
        "viewport": {"nodes": nodes, "edges": []},
    }


def _errors_reply(path: str, rates: dict[str, float] | None = None, watermark: str = "") -> Any:
    """The errors dashboard (hour grain) for the domain in ``path``.

    Default: a domain holding a downstream agent of the failing service has one bad hour, the
    others none. ``rates`` overrides by domain slug.
    """
    domain = path.split("/domains/", 1)[1].rsplit("/", 1)[0]
    downstream = set(WORLD.downstream_agent_ids)
    affected = {a["domain_id"] for a in WORLD.agents if a["id"] in downstream}
    rate = (rates or {}).get(domain.rsplit(":", 1)[-1], 0.4 if domain in affected else 0.0)
    if rate < 0:  # a negative rate stands for "the dashboard call failed"
        return check.Reply(500, {"reason": "dependency_transient"})
    points = [{"t": "2026-01-01T00:00:00Z", "value": {"value": rate, "status": "known"}}]
    return check.Reply(
        200,
        {
            "freshness": {"watermark": watermark},
            "series": [{"key": "error_rate", "points": points}],
        },
    )


class WorldClient(FakeClient):
    def __init__(self, parts: dict[str, Any]) -> None:
        super().__init__()
        self.parts = parts

    def get(
        self, path: str, query: Sequence[tuple[str, str]] = (), persona: str | None = None
    ) -> Any:
        if path.endswith("/errors"):
            return _errors_reply(path, self.parts.get("error_rates"), "2026-01-01T00:00:00Z")
        if path == check.ENTITIES_PATH:
            draft = ("lifecycle", "draft") in query
            return check.Reply(200, {"items": self.parts["drafts" if draft else "agents"]})
        if path.endswith("/viewport"):
            return check.Reply(200, self.parts["viewport"])
        return super().get(path, query, persona)


def _downstream_health(state: str) -> dict[str, str]:
    return {i.rsplit(":", 1)[-1]: state for i in WORLD.downstream_agent_ids}


def _world(parts: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    clock = iter(range(0, 10_000, 10))
    results = check.check_world(
        WorldClient(parts),
        [DOMAIN],
        WORLD,
        wait_seconds=30,
        poll_seconds=1,
        sleep=lambda _s: None,
        clock=lambda: float(next(clock)),
        **kwargs,
    )
    return {r.name: r for r in results}


def test_the_demo_world_passes_when_the_outage_shows() -> None:
    results = _world(_world_answers(_downstream_health("degraded")))
    assert all(r.state == check.PASSED for r in results.values()), results


def test_a_missing_curated_agent_fails() -> None:
    results = _world(_world_answers(_downstream_health("failing"), drop="journal-entry-agent"))
    assert results["curated_agents_present"].state == check.FAIL
    assert "journal-entry-agent" in results["curated_agents_present"].detail


def test_healthy_downstream_agents_fail_after_the_bounded_wait() -> None:
    results = _world(_world_answers())
    assert results["outage_downstream_health"].state == check.FAIL


def test_unknown_health_is_reported_not_checked() -> None:
    health = {a["id"].rsplit(":", 1)[-1]: "unknown" for a in WORLD.agents}
    results = _world(_world_answers(health))
    assert results["outage_downstream_health"].state == check.NOT_CHECKED


def test_the_incident_shows_in_the_affected_domains_error_rate_only() -> None:
    results = _world(_world_answers(_downstream_health("failing")))
    assert results["outage_domain_error_rate"].state == check.PASSED


def test_an_unreadable_unaffected_domain_is_not_counted_as_calm() -> None:
    """The incident shows in the affected domains, but one unaffected domain's call fails: the
    "others stay under it" half was never checked, so the row must not pass."""
    parts = _world_answers(_downstream_health("failing"))
    parts["error_rates"] = {"security-operations": -1.0}
    result = _world(parts)["outage_domain_error_rate"]
    assert result.state == check.NOT_CHECKED
    assert "security-operations" in result.detail


def test_an_error_hour_in_an_unaffected_domain_fails() -> None:
    parts = _world_answers(_downstream_health("failing"))
    parts["error_rates"] = {"security-operations": 0.3}
    result = _world(parts)["outage_domain_error_rate"]
    assert result.state == check.FAIL
    assert "security-operations" in result.detail


def test_an_incident_hour_not_aggregated_yet_is_not_checked_with_the_watermark() -> None:
    parts = _world_answers(_downstream_health("failing"))
    parts["error_rates"] = {"finance": 0.0}
    result = _world(parts)["outage_domain_error_rate"]
    assert result.state == check.NOT_CHECKED
    assert "finance" in result.detail and "watermark 2026-01-01" in result.detail


def test_missing_undeclared_drafts_fail() -> None:
    parts = _world_answers(_downstream_health("degraded"))
    parts["drafts"] = parts["drafts"][:2]
    assert _world(parts)["undeclared_agents_discovered"].state == check.FAIL


# -- guards, output and the whole run --------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000",
        "http://10.1.2.3:8000",
        "https://contoso.azurewebsites.net",
        "http://127.0.0.1.evil.example:8000",
        "ftp://127.0.0.1:8000",
    ],
)
def test_a_non_loopback_api_is_refused(url: str) -> None:
    with pytest.raises(check.GuardError):
        check.guard_environment(url, {})


def test_loopback_is_accepted_and_a_remote_cosmos_is_refused() -> None:
    assert check.guard_environment("http://127.0.0.1:8000/", {}) == "http://127.0.0.1:8000"
    with pytest.raises(check.GuardError):
        check.guard_environment(
            "http://127.0.0.1:8000", {"NS_COSMOS_ENDPOINT": "https://acct.documents.azure.com"}
        )
    with pytest.raises(check.GuardError):
        check.guard_environment("http://127.0.0.1:8000", {"NS_ENV": "prod"})


def _token_file(tmp_path: Path) -> Path:
    path = tmp_path / "operator.token"
    path.write_text(TOKEN, encoding="utf-8")
    return path


def test_main_refuses_a_non_loopback_url_with_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = check.main(
        ["--base-url", "http://203.0.113.9:8000", "--token-file", str(_token_file(tmp_path))],
        env={},
        client_factory=lambda *_: pytest.fail("the client must not be built"),
    )
    captured = capsys.readouterr()
    assert code == check.EXIT_REFUSED
    assert TOKEN not in captured.out + captured.err


def test_main_without_a_token_exits_2() -> None:
    assert check.main([], env={}) == check.EXIT_REFUSED


class _PassingClient(FakeClient):
    """Every manifest route has data; every feature is on; the world is as seeded."""

    def __init__(self, seen_tokens: list[str], token: str) -> None:
        super().__init__()
        seen_tokens.append(token)

    def get(
        self, path: str, query: Sequence[tuple[str, str]] = (), persona: str | None = None
    ) -> Any:
        if path == check.DOMAINS_PATH:
            return check.Reply(200, {"items": [{"domain_id": DOMAIN}]})
        if path.endswith("/errors"):
            return _errors_reply(path)
        if path == check.STATUS_PATH:
            return check.Reply(200, _status())
        if path == check.LIFECYCLE_PATH:
            return check.Reply(200, {"mode": "dry_run"})
        if path == check.COPILOT_PATH:
            return check.Reply(503, {"reason": "copilot_unconfigured"})
        if path == check.ENTITIES_PATH:
            draft = ("lifecycle", "draft") in query
            items = (
                [_entity(a.agent_id) for a in WORLD.undeclared_agents]
                if draft
                else [_entity(a["id"]) for a in WORLD.agents]
            )
            return check.Reply(200, {"items": items})
        if path.endswith("/viewport"):
            health = _downstream_health("failing")
            nodes = [
                {
                    "id": a["id"],
                    "kind": "agent",
                    "metrics": {"health": health.get(a["id"].rsplit(":", 1)[-1], "ok")},
                }
                for a in WORLD.agents
            ]
            return check.Reply(
                200, {"nodes": nodes, "edges": [], "coverage": {"state": "complete"}}
            )
        return check.Reply(200, _generic_body())


def _generic_body() -> dict[str, Any]:
    fields = (
        "items",
        "series",
        "coverage",
        "nodes",
        "intent",
        "id",
        "spans",
        "recommendation",
        "item_id",
        "server_id",
    )
    return {name: [1] for name in fields}


def test_a_whole_passing_run_exits_0_and_never_prints_the_token(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[str] = []
    argv = ["--token-file", str(_token_file(tmp_path)), "--wait-seconds", "1"]
    code = check.main(argv, env={}, client_factory=lambda _base, token: _PassingClient(seen, token))
    out = capsys.readouterr()
    assert code == 0, out.out
    assert seen == [TOKEN]  # the token reached the client factory only
    assert TOKEN not in out.out + out.err
    assert "switched_off" in out.out
    assert "PASS" in out.out
    # rows that are pending or could not be checked are counted in the banner, never hidden
    assert "not verified" in out.out


def test_json_output_is_parseable_and_token_free(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = check.main(
        ["--json", "--token-file", str(_token_file(tmp_path)), "--wait-seconds", "1"],
        env={},
        client_factory=lambda _base, token: _PassingClient([], token),
    )
    out = capsys.readouterr().out
    report = json.loads(out)
    assert code == 0
    assert report["ok"] is True
    assert TOKEN not in out
    assert {r["route"] for r in report["routes"]} == set(check.load_manifest_routes())


def test_a_failing_run_exits_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    class Empty(_PassingClient):
        def get(
            self, path: str, query: Sequence[tuple[str, str]] = (), persona: str | None = None
        ) -> Any:
            if path.startswith("/api/v1/dashboards/"):
                return check.Reply(200, {"series": []})
            return super().get(path, query, persona)

    code = check.main(
        ["--token-file", str(_token_file(tmp_path)), "--wait-seconds", "1"],
        env={},
        client_factory=lambda _base, token: Empty([], token),
    )
    out = capsys.readouterr().out
    assert code == check.EXIT_FAILED
    assert "FAIL" in out
    assert TOKEN not in out


def test_the_http_client_repr_hides_the_token() -> None:
    client = check.HttpClient("http://127.0.0.1:1", TOKEN)
    try:
        assert TOKEN not in repr(client)
    finally:
        client.close()


def test_an_empty_report_is_not_ok() -> None:
    assert not check.Report().ok


# -- token resolution (no test calls the real Azure CLI) --------------------------------------

IDS = {
    "NS_ENTRA_TENANT_ID": "tenant-0000",
    "NS_ENTRA_CLIENT_ID": "client-1111",
}
CLI_TOKEN = "cli-SENTINEL-token-9876543210"


class _Proc:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def _provider(calls: list[Any]) -> Any:
    def provide(environ: Any) -> str:
        calls.append(dict(environ))
        return CLI_TOKEN

    return provide


def test_a_token_file_flag_wins_over_everything(tmp_path: Path) -> None:
    calls: list[Any] = []
    env = {"NS_DEMO_CHECK_TOKEN_FILE": "nope", "NS_STAND_IN_TOKEN_FILE": "nope", **IDS}
    token = check.resolve_token(str(_token_file(tmp_path)), env, _provider(calls))
    assert token == TOKEN
    assert calls == []


def test_the_demo_env_file_beats_the_stand_in_file_and_the_cli(tmp_path: Path) -> None:
    other = tmp_path / "stand-in.token"
    other.write_text("stand-in-token", encoding="utf-8")
    calls: list[Any] = []
    env = {
        "NS_DEMO_CHECK_TOKEN_FILE": str(_token_file(tmp_path)),
        "NS_STAND_IN_TOKEN_FILE": str(other),
        **IDS,
    }
    assert check.resolve_token(None, env, _provider(calls)) == TOKEN
    assert calls == []


def test_the_stand_in_file_beats_the_cli(tmp_path: Path) -> None:
    calls: list[Any] = []
    env = {"NS_STAND_IN_TOKEN_FILE": str(_token_file(tmp_path)), **IDS}
    assert check.resolve_token(None, env, _provider(calls)) == TOKEN
    assert calls == []


def test_the_cli_is_used_only_when_no_file_is_set() -> None:
    calls: list[Any] = []
    assert check.resolve_token(None, IDS, _provider(calls)) == CLI_TOKEN
    assert len(calls) == 1


def test_an_unreadable_or_empty_token_file_does_not_fall_back_to_the_cli(tmp_path: Path) -> None:
    empty = tmp_path / "empty.token"
    empty.write_text("  ", encoding="utf-8")
    calls: list[Any] = []
    for path in (str(empty), str(tmp_path / "missing.token")):
        with pytest.raises(check.GuardError):
            check.resolve_token(path, IDS, _provider(calls))
    assert calls == []


def test_az_token_asks_for_the_api_audience_and_tenant() -> None:
    seen: list[list[str]] = []

    def run(argv: list[str], **_kw: Any) -> _Proc:
        seen.append(argv)
        return _Proc(stdout=f"{CLI_TOKEN}\n")

    token = check.az_token(IDS, which=lambda _n: "/bin/az", run=run)
    assert token == CLI_TOKEN
    argv = seen[0]
    assert argv[0] == "/bin/az"
    assert argv[1:5] == ["account", "get-access-token", "--resource", "client-1111"]
    assert argv[argv.index("--tenant") + 1] == "tenant-0000"


def test_az_token_prefers_the_first_configured_audience() -> None:
    seen: list[list[str]] = []

    def run(argv: list[str], **_kw: Any) -> _Proc:
        seen.append(argv)
        return _Proc(stdout=CLI_TOKEN)

    env = {**IDS, "NS_AUTH_AUDIENCES": " api://custom , other"}
    check.az_token(env, which=lambda _n: "/bin/az", run=run)
    assert seen[0][seen[0].index("--resource") + 1] == "api://custom"


def test_az_token_without_ids_exits_before_running_the_cli() -> None:
    def run(*_a: Any, **_k: Any) -> _Proc:
        pytest.fail("the CLI must not run without the ids")

    for env in ({}, {"NS_ENTRA_TENANT_ID": "t"}, {"NS_ENTRA_CLIENT_ID": "c"}):
        with pytest.raises(check.GuardError) as raised:
            check.az_token(env, which=lambda _n: "/bin/az", run=run)
        text = str(raised.value)
        assert "NS_ENTRA_TENANT_ID" in text
        assert "NS_ENTRA_CLIENT_ID" in text
        assert "az login" in text


def test_az_token_failures_are_actionable_and_never_echo_cli_output() -> None:
    def failing(*_a: Any, **_k: Any) -> _Proc:
        return _Proc(returncode=1, stdout=CLI_TOKEN, stderr=f"ERROR bearer {CLI_TOKEN}")

    def broken(*_a: Any, **_k: Any) -> _Proc:
        raise OSError(f"cannot run {CLI_TOKEN}")

    def silent(*_a: Any, **_k: Any) -> _Proc:
        return _Proc(stdout="")

    def on_path(_name: str) -> str:
        return "/bin/az"

    cases: list[tuple[Any, Any]] = [
        (lambda _n: None, failing),
        (on_path, failing),
        (on_path, broken),
        (on_path, silent),
    ]
    for which, run in cases:
        with pytest.raises(check.GuardError) as raised:
            check.az_token(IDS, which=which, run=run)
        text = str(raised.value)
        assert CLI_TOKEN not in text
        assert "NS_ENTRA_CLIENT_ID" in text
        assert "az login" in text


def test_az_command_runs_the_bundled_python_for_az_cmd(tmp_path: Path) -> None:
    bin_dir = tmp_path / "wbin"
    bin_dir.mkdir()
    (tmp_path / "python.exe").write_text("", encoding="utf-8")
    cmd = str(bin_dir / "az.cmd")
    assert check.az_command(cmd) == [str(tmp_path / "python.exe"), "-IBm", "azure.cli"]
    assert check.az_command("/usr/bin/az") == ["/usr/bin/az"]


def test_main_uses_the_provider_when_no_file_is_set_and_never_prints_the_token(
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen: list[str] = []
    for as_json in (False, True):
        argv = ["--wait-seconds", "1", *(["--json"] if as_json else [])]
        code = check.main(
            argv,
            env=IDS,
            client_factory=lambda _b, token: _PassingClient(seen, token),
            token_provider=_provider([]),
        )
        out = capsys.readouterr()
        assert code == 0, out.out
        assert CLI_TOKEN not in out.out + out.err
    assert seen == [CLI_TOKEN, CLI_TOKEN]


def test_main_with_a_failing_cli_exits_2_with_the_message_and_no_token(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(*_a: Any, **_k: Any) -> _Proc:
        return _Proc(returncode=1, stderr=f"AADSTS {CLI_TOKEN}")

    monkeypatch.setattr(check.shutil, "which", lambda _n: "/bin/az")
    monkeypatch.setattr(check.subprocess, "run", failing)
    code = check.main(
        [], env=IDS, client_factory=lambda *_: pytest.fail("the client must not be built")
    )
    err = capsys.readouterr().err
    assert code == check.EXIT_REFUSED
    assert CLI_TOKEN not in err
    assert "az login" in err


def test_main_with_missing_ids_exits_2_naming_the_variables(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = check.main([], env={}, token_provider=check.az_token)
    err = capsys.readouterr().err
    assert code == check.EXIT_REFUSED
    assert "NS_ENTRA_TENANT_ID" in err
    assert "az login" in err


@pytest.mark.parametrize("status", [401, 403])
def test_a_401_or_403_gives_the_grant_message_and_exit_2(
    status: int, capsys: pytest.CaptureFixture[str]
) -> None:
    class Refusing(FakeClient):
        def get(
            self, path: str, query: Sequence[tuple[str, str]] = (), persona: str | None = None
        ) -> Any:
            return check.Reply(status, {"reason": "forbidden"})

    code = check.main(
        ["--wait-seconds", "1"],
        env=IDS,
        client_factory=lambda *_: Refusing(),
        token_provider=_provider([]),
    )
    err = capsys.readouterr().err
    assert code == check.EXIT_REFUSED
    assert "not granted" in err
    assert "make demo-up OPERATOR_OID=" in err
    assert "make grant-operator" in err
    assert str(status) in err
    assert CLI_TOKEN not in err
