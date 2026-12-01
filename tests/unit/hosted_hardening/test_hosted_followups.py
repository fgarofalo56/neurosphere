"""PRP-67 follow-ups (issue 453): teardown PARTIAL exit, owned-storage pin, identifier scrub.

The shared fake runner is the one of ``tests/unit/gates/test_hosted_demo_refuses.py``; no Azure
call is made.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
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


smoke = _load("hosted_followups_smoke_under_test", SMOKE_SCRIPT)
F = _load("hosted_demo_fakes", FAKES_PATH)

STORAGE_ID = F._rid("Microsoft.Storage/storageAccounts", "nsdemostore")
TOPIC_ID = F._rid("Microsoft.EventGrid/systemTopics", "Microsoft-Defender-for-Storage-ab12cd34")


@pytest.fixture(autouse=True)
def _approved(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_LIVE_APPROVED", "1")


@pytest.fixture
def env(tmp_path: Path) -> Any:
    return F.Env(tmp_path)


class TopicAz(F.FakeAz):
    """The shared fake plus a readable system topic whose source is the demo storage account."""

    def __call__(self, args: Sequence[str]) -> Any:
        a = list(args)
        if a[:2] == ["resource", "show"]:
            self.calls.append(a)
            return F.R(0, json.dumps(STORAGE_ID), "")
        return super().__call__(args)


def _deploy_with_topic(env: Any) -> TopicAz:
    fake = TopicAz()
    env.fake = fake
    assert env.deploy() == 0
    fake.live.append({"id": TOPIC_ID, "type": "Microsoft.EventGrid/systemTopics"})
    fake.calls.clear()
    return fake


def _teardown(env: Any) -> int:
    return env.run("teardown", "--confirm", DEPLOYMENT_ID, infra=False)


def _deletes(fake: Any) -> list[list[str]]:
    return [c for c in fake.calls if any(w in c[:5] for w in ("delete", "remove"))]


# --------------------------------------------------------------------------- teardown PARTIAL


def test_exit_codes_are_named_constants() -> None:
    mod = F.load_script()
    assert (mod.EXIT_OK, mod.EXIT_FAILED, mod.EXIT_REFUSED, mod.EXIT_PARTIAL) == (0, 1, 2, 4)
    assert "4 partial" in (mod.__doc__ or "")


def test_teardown_that_leaves_the_group_is_partial_with_exit_4(env: Any) -> None:
    fake = _deploy_with_topic(env)
    assert _teardown(env) == 4
    assert fake.index("group", "delete") == -1
    evidence = env.evidence("teardown")
    assert evidence["result"] == "PARTIAL"
    assert evidence["errors"] == []
    assert "run teardown again" in evidence["details"]["teardown_incomplete"]


def test_rerunning_teardown_after_the_platform_removed_the_topic_finishes_it(env: Any) -> None:
    fake = _deploy_with_topic(env)
    assert _teardown(env) == 4
    fake.live = [r for r in fake.live if r["id"] != TOPIC_ID]  # the platform cleaned up
    fake.calls.clear()
    assert _teardown(env) == 0
    assert fake.count("group", "delete") == 1
    # A second same-day run gets a time-stamped name that sorts before the first; pick the newest.
    newest = max((env.tmp / "ev").glob("*-teardown.json"), key=lambda p: p.stat().st_mtime_ns)
    assert json.loads(newest.read_text(encoding="utf-8"))["result"] == "PASS"


def test_a_full_teardown_stays_pass_and_exit_0(env: Any) -> None:
    assert env.deploy() == 0
    assert _teardown(env) == 0
    evidence = env.evidence("teardown")
    assert evidence["result"] == "PASS"
    assert "teardown_incomplete" not in evidence["details"]


def test_a_refused_teardown_stays_exit_2(env: Any) -> None:
    _deploy_with_topic(env)
    assert env.run("teardown", "--confirm", "wrong-id", infra=False) == 2


# --------------------------------------------------------------------------- owned-storage pin


def _live_without_storage(fake: Any) -> None:
    fake.live = [r for r in fake.live if r["id"] != STORAGE_ID]


def test_topic_on_a_storage_account_missing_from_the_register_is_not_platform_managed(
    env: Any,
) -> None:
    fake = _deploy_with_topic(env)
    env.backend.rows = [r for r in env.backend.rows if r.resource_id != STORAGE_ID]
    (env.tmp / "state" / f"register-{DEPLOYMENT_ID}.json").unlink()
    _live_without_storage(fake)  # leave the topic as the only foreign resource
    assert _teardown(env) == 2
    assert _deletes(fake) == []


def test_topic_on_a_pre_existing_storage_account_is_not_platform_managed(env: Any) -> None:
    fake = _deploy_with_topic(env)
    from neurosphere_core.deploy.register.models import Ownership

    rows: list[Any] = []
    for row in env.backend.rows:
        if row.resource_id == STORAGE_ID:
            row = row.model_copy(
                update={
                    "ownership": Ownership.REUSED,
                    "created_by": "operator",
                    "consent_reference": "consent-1",
                }
            )
        rows.append(row)
    env.backend.rows = rows
    (env.tmp / "state" / f"register-{DEPLOYMENT_ID}.json").unlink()
    _live_without_storage(fake)
    assert _teardown(env) == 2
    assert _deletes(fake) == []


# --------------------------------------------------------------------------- scrub of known names

ALLOWLISTED_RG = "monitor"
ALLOWLISTED_SITE = "webapp"


def test_an_allowlisted_word_is_kept_without_the_known_names() -> None:
    line = smoke._az_error_line(f"ERROR: (ResourceGroupNotFound) Resource group '{ALLOWLISTED_RG}'")
    assert ALLOWLISTED_RG in line  # the documented residual the known-name pass closes


def test_known_names_are_replaced_before_the_allowlist_pass() -> None:
    line = smoke._az_error_line(
        f"ERROR: (ResourceGroupNotFound) Resource group '{ALLOWLISTED_RG}' and site "
        f"{ALLOWLISTED_SITE.upper()} were not found",
        known=[ALLOWLISTED_RG, ALLOWLISTED_SITE],
    )
    assert ALLOWLISTED_RG not in line.lower()
    assert ALLOWLISTED_SITE not in line.lower()
    assert "ResourceGroupNotFound" in line
    assert "were not found" in line


def test_known_name_inside_a_longer_word_is_left_alone() -> None:
    assert smoke._replace_known("monitoring monitor", ["monitor"]) == "monitoring <redacted>"


def _health_az(stderr: str) -> Any:
    def az(args: Sequence[str]) -> Any:
        if args[:2] == ["webapp", "show"]:
            return smoke.AzResult(
                0, json.dumps({"state": "Running", "id": "/subscriptions/s/x"}), ""
            )
        return smoke.AzResult(1, "", stderr)

    return az


def _edge(request: httpx.Request) -> httpx.Response:
    if request.url.host == API_HOST:
        return httpx.Response(403)
    if request.url.path == "/config.json":
        body = {
            "cloud": "commercial",
            "tenantId": "11111111-1111-4111-8111-111111111111",
            "clientId": "22222222-2222-4222-8222-222222222222",
            "apiBaseUrl": "/",
            "apiScope": "api://x/access_as_user",
        }
        return httpx.Response(200, json=body, headers={"Cache-Control": "no-store"})
    if request.url.path == "/":
        return httpx.Response(200)
    if request.url.path == "/api/v1/me/domains":
        return httpx.Response(401)
    if request.url.path == "/api/v1/ingest/otlp/traces" and request.method == "POST":
        return httpx.Response(401)
    return httpx.Response(404)


def _health_detail(site: Any, stderr: str, known: Sequence[str] = ()) -> str:
    result = smoke.run_smoke(
        frontend_url=FRONTEND,
        api_host=API_HOST,
        sites=[site],
        az_runner=_health_az(stderr),
        transport=httpx.MockTransport(_edge),
        sleep=lambda _seconds: None,
        known_names=known,
    )
    return str(next(c for c in result.checks if c.name == f"site-health:{site.name}").detail)


def test_smoke_detail_drops_an_rg_and_site_named_like_allowlisted_words() -> None:
    site = smoke.SiteTarget(ALLOWLISTED_SITE, ALLOWLISTED_RG)
    detail = _health_detail(
        site, f"ERROR: (ResourceNotFound) site {ALLOWLISTED_SITE} in group {ALLOWLISTED_RG}"
    )
    tail = detail.split("failed: ", 1)[1]
    assert ALLOWLISTED_RG not in tail.lower()
    assert ALLOWLISTED_SITE not in tail.lower()
    assert "ResourceNotFound" in tail


def test_smoke_detail_drops_extra_known_names_such_as_the_deployment_id() -> None:
    site = smoke.SiteTarget("nsdemo-api", "rg-demo")
    detail = _health_detail(site, "ERROR: (Forbidden) deployment permission", known=["permission"])
    assert "permission" not in detail.split("failed: ", 1)[1].lower()
