"""PRP-67 item 4: hosted gate script hardening (smoke, budget start, refusal evidence, teardown).

Nothing calls Azure: the smoke uses ``httpx.MockTransport`` and a fake ``az`` runner, the
teardown tests reuse the shared fake runner of ``tests/unit/gates/test_hosted_demo_refuses.py``.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[3]
SMOKE_SCRIPT = ROOT / "scripts" / "gates" / "_hosted_demo_smoke.py"
FAKES_PATH = ROOT / "tests" / "unit" / "gates" / "test_hosted_demo_refuses.py"
DEPLOYMENT_ID = "hosted-rg-ns-demo-test"
FRONTEND = "https://nsdemo-ui.azurewebsites.net"
API_HOST = "nsdemo-api.azurewebsites.net"


def _load(name: str, path: Path) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


smoke = _load("hosted_hardening_smoke_under_test", SMOKE_SCRIPT)
F = _load("hosted_demo_fakes", FAKES_PATH)


@pytest.fixture(autouse=True)
def _approved(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_LIVE_APPROVED", "1")


@pytest.fixture
def env(tmp_path: Path) -> Any:
    return F.Env(tmp_path)


# --------------------------------------------------------------------------- smoke: edge checks


class Edge:
    def __init__(self) -> None:
        self.statuses: dict[str, int] = {
            "/readyz": 404,
            "/readyz/": 404,
            "/api/v1/ingest/otlp/traces": 401,
        }
        self.seen: list[tuple[str, str]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.seen.append((request.method, request.url.path))
        path = request.url.path
        if request.url.host == API_HOST:
            return httpx.Response(403)
        if path == "/":
            return httpx.Response(200)
        if path == "/config.json":
            body = {
                "cloud": "commercial",
                "tenantId": "11111111-1111-4111-8111-111111111111",
                "clientId": "22222222-2222-4222-8222-222222222222",
                "apiBaseUrl": "/",
                "apiScope": "api://x/access_as_user",
            }
            return httpx.Response(200, json=body, headers={"Cache-Control": "no-store"})
        if path == "/api/v1/me/domains":
            return httpx.Response(401)
        if path == "/api/v1/ingest/otlp/traces" and request.method != "POST":
            return httpx.Response(405)
        return httpx.Response(self.statuses.get(path, 404))


class HealthyAz:
    def __call__(self, args: Sequence[str]) -> Any:
        if args[:2] == ["webapp", "show"]:
            return smoke.AzResult(
                0, json.dumps({"state": "Running", "id": "/subscriptions/s/x"}), ""
            )
        body = {"value": [{"timeseries": [{"data": [{"average": 100.0}]}]}]}
        return smoke.AzResult(0, json.dumps(body), "")


def _run(edge: Edge, az: Any = None, sites: Sequence[Any] = ()) -> Any:
    return smoke.run_smoke(
        frontend_url=FRONTEND,
        api_host=API_HOST,
        sites=list(sites),
        az_runner=az or HealthyAz(),
        transport=httpx.MockTransport(edge.handler),
        sleep=lambda _seconds: None,
    )


def _check(result: Any, name: str) -> Any:
    return next(c for c in result.checks if c.name == name)


def test_readyz_passes_only_on_exactly_404_for_both_spellings() -> None:
    result = _run(Edge())
    assert result.ok, result.failures
    assert _check(result, "readyz-not-proxied").passed


@pytest.mark.parametrize("path", ["/readyz", "/readyz/"])
@pytest.mark.parametrize("status", [200, 204, 301, 302, 401, 403, 500, 503])
def test_readyz_any_status_but_404_fails_on_either_path(path: str, status: int) -> None:
    edge = Edge()
    edge.statuses[path] = status
    result = _run(edge)
    assert not _check(result, "readyz-not-proxied").passed
    assert {c.name for c in result.failures} == {"readyz-not-proxied"}


def test_readyz_spa_fallback_200_on_the_trailing_slash_is_the_case_that_must_fail() -> None:
    edge = Edge()
    edge.statuses["/readyz/"] = 200
    detail = _check(_run(edge), "readyz-not-proxied").detail
    assert "GET /readyz/ -> 200" in detail
    assert "GET /readyz -> 404" in detail


def test_ingest_unauthenticated_post_answering_401_passes() -> None:
    edge = Edge()
    check = _check(_run(edge), "ingest-unauthenticated-401")
    assert check.passed
    assert ("POST", "/api/v1/ingest/otlp/traces") in edge.seen


def test_ingest_503_fails_and_names_the_producer_store() -> None:
    edge = Edge()
    edge.statuses["/api/v1/ingest/otlp/traces"] = 503
    check = _check(_run(edge), "ingest-unauthenticated-401")
    assert not check.passed
    assert "503" in check.detail
    assert "producer store" in check.detail
    assert "PRP-41" in check.detail


@pytest.mark.parametrize("status", [200, 202, 400, 403, 404, 500])
def test_ingest_anything_but_401_fails(status: int) -> None:
    edge = Edge()
    edge.statuses["/api/v1/ingest/otlp/traces"] = status
    assert not _check(_run(edge), "ingest-unauthenticated-401").passed


def test_ingest_transport_error_is_a_failed_check_not_an_exception() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/api/v1/ingest"):
            raise httpx.ConnectError("refused", request=request)
        return Edge().handler(request)

    result = smoke.run_smoke(
        frontend_url=FRONTEND,
        api_host=API_HOST,
        sites=[],
        az_runner=HealthyAz(),
        transport=httpx.MockTransport(boom),
        sleep=lambda _seconds: None,
    )
    check = _check(result, "ingest-unauthenticated-401")
    assert not check.passed
    assert "ConnectError" in check.detail


# --------------------------------------------------------------------------- smoke: retry


class SequencedAz:
    """``webapp show`` is healthy; metric reads answer from a fixed script of outcomes."""

    def __init__(self, outcomes: Sequence[float | str | None]) -> None:
        self.outcomes = list(outcomes)
        self.metric_reads = 0

    def __call__(self, args: Sequence[str]) -> Any:
        if args[:2] == ["webapp", "show"]:
            return smoke.AzResult(
                0, json.dumps({"state": "Running", "id": "/subscriptions/s/x"}), ""
            )
        index = min(self.metric_reads, len(self.outcomes) - 1)
        self.metric_reads += 1
        outcome = self.outcomes[index]
        if isinstance(outcome, str):
            return smoke.AzResult(1, "", outcome)
        data = [] if outcome is None else [{"average": outcome}]
        return smoke.AzResult(0, json.dumps({"value": [{"timeseries": [{"data": data}]}]}), "")


def _smoke_with_sleeps(az: SequencedAz) -> tuple[Any, list[float]]:
    sleeps: list[float] = []
    result = smoke.run_smoke(
        frontend_url=FRONTEND,
        api_host=API_HOST,
        sites=[smoke.SiteTarget("nsdemo-api", "rg-demo")],
        az_runner=az,
        transport=httpx.MockTransport(Edge().handler),
        sleep=sleeps.append,
    )
    return result, sleeps


def test_health_check_passes_on_a_later_attempt_after_waiting() -> None:
    az = SequencedAz([None, 50.0, 100.0])
    result, sleeps = _smoke_with_sleeps(az)
    assert _check(result, "site-health:nsdemo-api").passed
    assert az.metric_reads == 3
    assert sleeps == list(smoke.METRIC_BACKOFF_SECONDS)


def test_health_check_stops_after_the_bounded_number_of_attempts() -> None:
    az = SequencedAz([0.0])
    result, sleeps = _smoke_with_sleeps(az)
    check = _check(result, "site-health:nsdemo-api")
    assert not check.passed
    assert az.metric_reads == smoke.METRIC_ATTEMPTS == 3
    assert len(sleeps) == smoke.METRIC_ATTEMPTS - 1
    assert "after 3 attempts" in check.detail


def test_health_check_does_not_sleep_when_the_first_read_is_healthy() -> None:
    az = SequencedAz([100.0])
    result, sleeps = _smoke_with_sleeps(az)
    assert _check(result, "site-health:nsdemo-api").passed
    assert az.metric_reads == 1
    assert sleeps == []


def test_health_check_retries_a_failed_metric_call_then_passes() -> None:
    az = SequencedAz(["ERROR: (ServiceUnavailable) try again later", 100.0])
    result, _ = _smoke_with_sleeps(az)
    assert _check(result, "site-health:nsdemo-api").passed


# --------------------------------------------------------------------------- smoke: az scrub

TENANT_NAME = "contoso-prod.onmicrosoft.com"
RG_NAME = "rg-contoso-neurosphere-prod-eastus2"
SITE_NAME = "contoso-ns-api-prod"
TENANT_GUID = "9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f"


@pytest.mark.parametrize(
    "stderr",
    [
        f"ERROR: (ResourceNotFound) The Resource 'Microsoft.Web/sites/{SITE_NAME}' under "
        f"resource group '{RG_NAME}' was not found.",
        f"ERROR: (AuthorizationFailed) The client '{TENANT_NAME}' with object id "
        f"'{TENANT_GUID}' does not have authorization to perform action over scope "
        f"'/subscriptions/{TENANT_GUID}/resourceGroups/{RG_NAME}'",
        f"ERROR: Failed for {SITE_NAME} in {RG_NAME} tenant {TENANT_NAME}",
        f"ERROR: Resource {RG_NAME.upper()}/{SITE_NAME.upper()} is invalid",
    ],
)
def test_az_error_scrub_keeps_no_resource_group_site_or_tenant_name(stderr: str) -> None:
    line = smoke._az_error_line(stderr)
    for secret in (RG_NAME, SITE_NAME, TENANT_NAME, TENANT_GUID, "contoso", "onmicrosoft"):
        assert secret.lower() not in line.lower()
    assert "https://" not in line


def test_az_error_scrub_keeps_the_error_code_and_plain_words() -> None:
    line = smoke._az_error_line(
        f"ERROR: (AuthorizationFailed) The client does not have authorization for {SITE_NAME}"
    )
    assert "AuthorizationFailed" in line
    assert "does not have authorization" in line
    assert SITE_NAME not in line
    assert "<redacted>" in line


def test_az_error_scrub_takes_only_the_first_line_and_bounds_length() -> None:
    line = smoke._az_error_line("ERROR: bad request\n" + RG_NAME + "\n")
    assert line == "ERROR: bad request"
    assert len(smoke._az_error_line("error " * 200)) <= 200


def test_az_error_scrub_reaches_the_smoke_detail() -> None:
    def az(args: Sequence[str]) -> Any:
        if args[:2] == ["webapp", "show"]:
            return smoke.AzResult(
                0, json.dumps({"state": "Running", "id": "/subscriptions/s/x"}), ""
            )
        return smoke.AzResult(1, "", f"ERROR: (Forbidden) {RG_NAME} {SITE_NAME}")

    result = _run(Edge(), az, sites=[smoke.SiteTarget("nsdemo-api", "rg-demo")])
    detail = _check(result, "site-health:nsdemo-api").detail
    assert "Forbidden" in detail
    assert RG_NAME not in detail
    assert SITE_NAME not in detail


# --------------------------------------------------------------------------- budget start date


def test_default_budget_start_is_first_of_month_midnight_utc() -> None:
    cm = F.load_script().cm
    assert cm.default_budget_start(date(2026, 12, 17)) == "2026-12-01T00:00:00Z"
    assert cm.BUDGET_START_RE.fullmatch(cm.default_budget_start())


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("2026-12-01T00:00:00Z", "2026-12-01T00:00:00Z"),
        ("2026-12-01", "2026-12-01T00:00:00Z"),
        (" 2027-01-01 ", "2027-01-01T00:00:00Z"),
    ],
)
def test_normalize_budget_start_accepts_the_first_of_a_month(given: str, expected: str) -> None:
    assert F.load_script().cm.normalize_budget_start(given) == expected


@pytest.mark.parametrize(
    "bad",
    [
        "2026-12-02",
        "2026-12-15T00:00:00Z",
        "2026-12-01T01:00:00Z",
        "2026-12-01T00:00:00",
        "2026-12-01T00:00:00+00:00",
        "2026-13-01T00:00:00Z",
        "2026-00-01",
        "12/01/2026",
        "december",
        "2026-12-01T00:00:00Z extra",
    ],
)
def test_plan_refuses_a_malformed_budget_start_with_zero_calls(env: Any, bad: str) -> None:
    assert env.run("plan", overrides={"--budget-start-date": bad}) == 2
    assert env.fake.calls == []
    assert not list((env.tmp / "ev").glob("*-plan.json"))


def test_plan_refusal_message_names_the_required_format(
    env: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    assert env.run("plan", overrides={"--budget-start-date": "2026-12-15"}) == 2
    assert "yyyy-MM-01T00:00:00Z" in capsys.readouterr().err


def test_plan_sends_the_normalised_budget_start_to_the_template(env: Any) -> None:
    assert env.run("plan", overrides={"--budget-start-date": "2026-10-01"}) == 0
    sent = env.fake.params_seen["parameters"]["budgetStartDate"]["value"]
    assert sent == "2026-10-01T00:00:00Z"


def test_plan_default_budget_start_matches_the_required_format(env: Any) -> None:
    assert env.run("plan") == 0
    sent = env.fake.params_seen["parameters"]["budgetStartDate"]["value"]
    assert env.mod.cm.BUDGET_START_RE.fullmatch(sent)


# --------------------------------------------------------------------------- refusal evidence


def _refusal_files(env: Any, command: str) -> list[Path]:
    return sorted((env.tmp / "ev").glob(f"*-{command}-refused.json"))


def test_refused_plan_writes_scrubbed_evidence_and_exits_2(env: Any) -> None:
    assert env.run("plan", overrides={"--budget-start-date": "2026-12-15"}) == 2
    files = _refusal_files(env, "plan")
    assert len(files) == 1
    data = json.loads(files[0].read_text(encoding="utf-8"))
    assert data["command"] == "plan"
    assert data["result"] == "REFUSED"
    assert data["exit_code"] == 2
    assert data["changes_made"] is False
    assert "budget-start-date" in data["refusal"]
    assert data["started_utc"].endswith("Z")
    assert data["finished_utc"].endswith("Z")
    assert env.fake.calls == []


def test_refusal_evidence_contains_no_identifier_in_json_or_markdown(env: Any) -> None:
    assert env.run("plan", overrides={"--budget-start-date": "2026-12-15"}) == 2
    for path in (env.tmp / "ev").iterdir():
        text = path.read_text(encoding="utf-8")
        for forbidden in (F.SUB, F.RG, DEPLOYMENT_ID, F.TENANT, F.APP_ID, "frank", "nsdemo"):
            assert forbidden.lower() not in text.lower()


def test_refusal_message_that_quotes_the_deployment_id_is_redacted(
    env: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    assert env.run("teardown", "--confirm", "wrong-id", infra=False) == 2
    # The console message names the deployment id (operator-facing), the evidence must not.
    assert DEPLOYMENT_ID in capsys.readouterr().err
    text = _refusal_files(env, "teardown")[0].read_text(encoding="utf-8")
    assert DEPLOYMENT_ID not in text
    assert F.RG not in text
    assert "--confirm must equal the deployment id" in text


def test_refusal_does_not_overwrite_or_masquerade_as_a_normal_run_evidence(env: Any) -> None:
    assert env.run("plan", overrides={"--budget-start-date": "2026-12-15"}) == 2
    assert not list((env.tmp / "ev").glob("*-plan.json"))
    assert env.run("plan") == 0
    assert len(list((env.tmp / "ev").glob("*-plan.json"))) == 1


def test_unwritable_evidence_dir_does_not_change_the_exit_code(
    env: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    argv = ["plan", *env.common(), *env.infra({"--budget-start-date": "2026-12-15"})]
    argv[argv.index("--evidence-dir") + 1] = str(blocker / "ev")
    rc = env.mod.main(
        argv, runner=env.fake, work_dir=env.tmp / "work", backend_factory=lambda e, d: env.backend
    )
    assert rc == 2
    assert "refusal evidence not written" in capsys.readouterr().err


def test_refusal_evidence_is_not_written_when_approval_is_missing(
    env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NS_LIVE_APPROVED", raising=False)
    assert env.mod.main([], runner=env.fake, work_dir=env.tmp) == 2
    assert not (env.tmp / "ev").exists()


# --------------------------------------------------------------------------- platform_managed

STORAGE_ID = F._rid("Microsoft.Storage/storageAccounts", "nsdemostore")
TOPIC_ID = F._rid("Microsoft.EventGrid/systemTopics", "Microsoft-Defender-for-Storage-ab12cd34")


class TopicAz(F.FakeAz):
    """The shared fake plus a readable system topic and an optional platform clean-up."""

    def __init__(self, source: str | None = STORAGE_ID, platform_removes: bool = False) -> None:
        super().__init__()
        self.source = source
        self.platform_removes = platform_removes

    def __call__(self, args: Sequence[str]) -> Any:
        a = list(args)
        if a[:2] == ["resource", "show"]:
            self.calls.append(a)
            if self.source is None:
                return F.R(1, "", "ERROR: (Forbidden) not allowed")
            return F.R(0, json.dumps(self.source), "")
        result = super().__call__(args)
        if self.platform_removes and a[:2] == ["resource", "delete"] and STORAGE_ID in a:
            self.live = [r for r in self.live if r["id"] != TOPIC_ID]
        return result


def _deploy_with_topic(env: Any, fake: TopicAz) -> None:
    env.fake = fake
    assert env.deploy() == 0
    fake.live.append({"id": TOPIC_ID, "type": "Microsoft.EventGrid/systemTopics"})
    fake.calls.clear()


def _deletes(fake: Any) -> list[list[str]]:
    return [c for c in fake.calls if any(w in c[:5] for w in ("delete", "remove"))]


def _teardown(env: Any) -> int:
    return env.run("teardown", "--confirm", DEPLOYMENT_ID, infra=False)


def test_no_delete_call_is_ever_issued_for_a_system_topic(env: Any) -> None:
    _deploy_with_topic(env, TopicAz())
    assert _teardown(env) == 4  # PARTIAL: the group stays while the topic lives
    for call in env.fake.calls:
        if any(w in call[:5] for w in ("delete", "remove")):
            assert not any("systemtopics" in arg.lower() for arg in call), call
    # Not even a rest DELETE or a group-wide resource delete names the topic.
    assert not any(TOPIC_ID.lower() in arg.lower() for c in _deletes(env.fake) for arg in c)


def test_teardown_deletes_the_storage_account_and_reports_the_child_left_to_the_platform(
    env: Any,
) -> None:
    _deploy_with_topic(env, TopicAz())
    assert _teardown(env) == 4
    storage_deletes = [c for c in _deletes(env.fake) if STORAGE_ID in c]
    assert len(storage_deletes) == 1
    evidence = env.evidence("teardown")
    assert evidence["result"] == "PARTIAL"
    managed = [s for s in evidence["steps"] if s["step"] == "platform-managed"]
    assert len(managed) == 1
    assert "left to the platform" in managed[0]["detail"]
    assert len(evidence["details"]["platform_managed"]) == 1
    assert evidence["details"]["platform_managed"][0].endswith(TOPIC_ID.lower().split("/")[-1])


def test_group_is_not_deleted_while_the_platform_child_is_still_present(env: Any) -> None:
    _deploy_with_topic(env, TopicAz())
    assert _teardown(env) == 4
    assert env.fake.index("group", "delete") == -1
    step = next(
        s for s in env.evidence("teardown")["steps"] if s["step"] == "remove:resource-group"
    )
    assert step["status"] == "skipped"


def test_group_is_deleted_once_the_platform_has_removed_the_child(env: Any) -> None:
    _deploy_with_topic(env, TopicAz(platform_removes=True))
    assert _teardown(env) == 0
    assert env.fake.count("group", "delete") == 1
    assert not any(TOPIC_ID.lower() in arg.lower() for c in _deletes(env.fake) for arg in c)


def test_source_match_is_case_insensitive(env: Any) -> None:
    _deploy_with_topic(env, TopicAz(source=STORAGE_ID.upper()))
    assert _teardown(env) == 4
    assert len([c for c in _deletes(env.fake) if STORAGE_ID in c]) == 1


@pytest.mark.parametrize(
    "source",
    [
        None,  # unreadable: unknown, so it stays "not ours"
        F._rid("Microsoft.Storage/storageAccounts", "someoneelsestore"),
        F._rid("Microsoft.KeyVault/vaults", "nsdemo-kv"),
        "",
    ],
)
def test_system_topic_without_an_owned_storage_source_still_refuses(
    env: Any, source: str | None
) -> None:
    _deploy_with_topic(env, TopicAz(source=source))
    assert _teardown(env) == 2
    assert _deletes(env.fake) == []


def test_a_name_that_looks_like_defender_does_not_qualify_by_itself(env: Any) -> None:
    fake = TopicAz(source=F._rid("Microsoft.Storage/storageAccounts", "foreign"))
    _deploy_with_topic(env, fake)
    assert "defender" in TOPIC_ID.lower()
    assert _teardown(env) == 2
    assert _deletes(fake) == []


def test_unknown_foreign_resource_of_another_type_still_refuses_next_to_a_managed_topic(
    env: Any,
) -> None:
    fake = TopicAz()
    _deploy_with_topic(env, fake)
    fake.live.append({"id": F._rid("Microsoft.Storage/storageAccounts", "theirs"), "type": "x/y"})
    assert _teardown(env) == 2
    assert _deletes(fake) == []


def test_a_registered_system_topic_row_is_never_deleted_either(env: Any) -> None:
    fake = TopicAz()
    fake.changes.append({"changeType": "Create", "resourceId": TOPIC_ID})
    env.fake = fake
    fake.appear_on_deploy.append({"id": TOPIC_ID, "type": "Microsoft.EventGrid/systemTopics"})
    assert env.deploy() == 0
    fake.calls.clear()
    assert _teardown(env) == 0
    assert not any(TOPIC_ID.lower() in arg.lower() for c in _deletes(fake) for arg in c)


def test_platform_managed_ids_matches_on_type_and_owned_source_only() -> None:
    mod = F.load_script()
    topic_other_type = F._rid("Microsoft.Web/sites", "Microsoft-Defender-for-Storage-x")
    got = mod.platform_managed_ids(
        {
            TOPIC_ID: STORAGE_ID.upper() + "/",
            F._rid("Microsoft.EventGrid/systemTopics", "other"): "/subscriptions/x/other",
            F._rid("Microsoft.EventGrid/systemTopics", "unreadable"): None,
            topic_other_type: STORAGE_ID,
        },
        [STORAGE_ID],
    )
    assert got == {TOPIC_ID.lower()}


# --------------------------------------------------------------------------- register remove


class RecordingBackend:
    def __init__(self, fail: bool = False) -> None:
        self.removed: list[tuple[str, list[str]]] = []
        self.fail = fail

    def put_rows(self, rows: Sequence[Any]) -> None:
        _ = rows

    def list_rows(self, deployment_id: str) -> list[Any]:
        _ = deployment_id
        return []

    def remove_rows(self, deployment_id: str, resource_ids: Sequence[str]) -> None:
        if self.fail:
            raise RuntimeError("secret-looking detail that must not be printed")
        self.removed.append((deployment_id, list(resource_ids)))


def _book(backend: Any, tmp_path: Path, *ids: str) -> Any:
    cm = F.load_script().cm
    book = cm.RegisterBook("dep-1", tmp_path / "state", backend)
    book.rows = [SimpleNamespace(resource_id=i) for i in ids]
    return book


def test_register_remove_deletes_local_and_backend_rows(tmp_path: Path) -> None:
    backend = RecordingBackend()
    book = _book(backend, tmp_path, "/subscriptions/s/A", "/subscriptions/s/B")
    removed = book.remove(["/SUBSCRIPTIONS/S/a"])
    assert removed == 1
    assert [r.resource_id for r in book.rows] == ["/subscriptions/s/B"]
    assert backend.removed == [("dep-1", ["/subscriptions/s/a"])]


def test_register_remove_with_nothing_to_remove_does_not_call_the_backend(tmp_path: Path) -> None:
    backend = RecordingBackend()
    book = _book(backend, tmp_path, "/subscriptions/s/A")
    removed = book.remove([])
    assert removed == 0
    assert backend.removed == []


def test_register_remove_backend_failure_is_reported_by_save_not_hidden(tmp_path: Path) -> None:
    book = _book(RecordingBackend(fail=True), tmp_path, "/subscriptions/s/A")
    removed = book.remove(["/subscriptions/s/A"])
    assert removed == 1
    problems = book.save()
    assert any("Cosmos register row delete failed (RuntimeError)" in p for p in problems)
    assert not any("secret-looking" in p for p in problems)
    assert book.save() == []  # reported once


def test_a_refused_cosmos_register_write_says_why_and_what_to_do() -> None:
    """Issue 560: every plain deploy ended with a bare "(ForbiddenError)" and exit 1."""
    from neurosphere_core.errors import ForbiddenError

    cm = F.load_script().cm
    refused = ForbiddenError("forbidden")
    refused.__cause__ = RuntimeError("secret-looking detail that must not be printed")
    line = cm._register_write_problem(refused)
    assert line.startswith("Cosmos register write failed (ForbiddenError): ")
    assert "seed-access --grant" in line
    assert "seed-access --revoke" in line
    assert "deployment itself is not affected" in line
    assert "secret-looking" not in line


def test_a_register_rule_refusal_is_not_reported_as_missing_access() -> None:
    from neurosphere_core.errors import ForbiddenError

    cm = F.load_script().cm
    line = cm._register_write_problem(
        ForbiddenError("register ownership cannot be downgraded from reused/shared")
    )
    assert "ownership rule" in line
    assert "cannot be downgraded" in line
    assert "seed-access" not in line


def test_another_register_write_error_shows_its_type_only() -> None:
    cm = F.load_script().cm
    line = cm._register_write_problem(RuntimeError("secret-looking detail"))
    assert line == "Cosmos register write failed (RuntimeError)"


def test_the_seed_access_blob_role_is_the_one_the_templates_assign() -> None:
    """The script's id was wrong (issue 560), so every seed-access grant stopped at the blob
    role with RoleDefinitionDoesNotExist. The Bicep modules deploy with theirs, so they agree."""
    cm = F.load_script().cm
    for module in ("messaging-data.bicep", "governance-rbac.bicep"):
        text = (ROOT / "infra" / "demo" / "modules" / module).read_text(encoding="utf-8")
        assert f"var storageBlobDataContributor = '{cm.BLOB_CONTRIBUTOR_ROLE}'" in text, module


def test_register_remove_tolerates_a_backend_without_remove_rows(tmp_path: Path) -> None:
    class Legacy:
        def put_rows(self, rows: Sequence[Any]) -> None:
            _ = rows

    book = _book(Legacy(), tmp_path, "/subscriptions/s/A")
    removed = book.remove(["/subscriptions/s/A"])
    assert removed == 1
    assert book.save() == []


def test_register_remove_without_a_backend_only_drops_local_rows(tmp_path: Path) -> None:
    book = _book(None, tmp_path, "/subscriptions/s/A")
    removed = book.remove(["/subscriptions/s/A"])
    assert removed == 1


# --------------------------------------------------------------------------- Cosmos remove_rows


class _FakeContainer:
    def __init__(self, missing: set[str], boom: bool = False) -> None:
        self.deleted: list[tuple[str, str]] = []
        self.missing = missing
        self.boom = boom

    async def delete_item(self, item: str, partition_key: str) -> None:
        from azure.cosmos.exceptions import CosmosHttpResponseError, CosmosResourceNotFoundError

        if self.boom:
            raise CosmosHttpResponseError(status_code=500, message="server error")
        if item in self.missing:
            raise CosmosResourceNotFoundError(status_code=404, message="not found")
        self.deleted.append((item, partition_key))


def _patch_cosmos(monkeypatch: pytest.MonkeyPatch, container: _FakeContainer) -> dict[str, bool]:
    import azure.cosmos.aio as cosmos_aio
    import azure.identity.aio as identity_aio

    closed = {"client": False, "cred": False}

    class FakeDatabase:
        def get_container_client(self, name: str) -> _FakeContainer:
            assert name == F.load_script().cm.REGISTER_CONTAINER
            return container

    class FakeClient:
        def __init__(self, endpoint: str, credential: object) -> None:
            _ = (endpoint, credential)

        def get_database_client(self, name: str) -> FakeDatabase:
            _ = name
            return FakeDatabase()

        async def close(self) -> None:
            closed["client"] = True

    class FakeCred:
        async def close(self) -> None:
            closed["cred"] = True

    monkeypatch.setattr(cosmos_aio, "CosmosClient", FakeClient)
    monkeypatch.setattr(identity_aio, "DefaultAzureCredential", FakeCred)
    return closed


def test_cosmos_backend_remove_rows_deletes_each_row_and_tolerates_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from neurosphere_core.deploy.register.cosmos_store import row_document_id

    gone, present = "/subscriptions/s/gone", "/subscriptions/s/present"
    container = _FakeContainer(missing={row_document_id(gone)})
    closed = _patch_cosmos(monkeypatch, container)
    backend = F.load_script().CosmosRegisterBackend("https://x.invalid:443/", "db")
    backend.remove_rows("dep-1", [gone, present])
    assert container.deleted == [(row_document_id(present), "dep-1")]
    assert closed == {"client": True, "cred": True}


def test_cosmos_backend_remove_rows_reports_other_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from azure.cosmos.exceptions import CosmosHttpResponseError

    closed = _patch_cosmos(monkeypatch, _FakeContainer(missing=set(), boom=True))
    backend = F.load_script().CosmosRegisterBackend("https://x.invalid:443/", "db")
    with pytest.raises(CosmosHttpResponseError):
        backend.remove_rows("dep-1", ["/subscriptions/s/a"])
    assert closed == {"client": True, "cred": True}
