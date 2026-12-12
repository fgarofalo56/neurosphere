"""PRP-109 item 5: the hosted north-star seed and teardown, against a fake HTTP API (no network)."""

from __future__ import annotations

import importlib
import importlib.util
import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import unquote, urlsplit

import pytest

REPO = Path(__file__).resolve().parents[3]
GATES = REPO / "scripts" / "gates"
BASE = "https://front.example.invalid"
CUSTOMER = "acme"
TOKEN = "tok-" + "n0t-a-real-value"
VAULT = "https://nsvault.vault.azure.net/secrets/"
ENDPOINT = VAULT + "webhook-url"
HMAC = VAULT + "webhook-hmac"
HOST = "hooks.example.invalid"


def _load(name: str, filename: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, GATES / filename)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


teardown = _load("north_star_teardown_under_test", "north_star_teardown.py")
seed = importlib.import_module("north_star_seed")  # the module the teardown imported


class FakeApi:
    """An in-memory stand-in for the routes the two scripts use. Records every request."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str]] = []
        self.bodies: list[tuple[str, str, Any]] = []
        self.headers_seen: list[Mapping[str, str]] = []
        self.domains: dict[str, dict[str, Any]] = {}
        self.entities: dict[str, dict[str, Any]] = {}
        self.policies: dict[str, dict[str, Any]] = {}
        self.channels: dict[str, dict[str, Any]] = {}
        self.subscriptions: dict[str, dict[str, Any]] = {}
        self.settings: dict[str, dict[str, Any]] = {}
        self.intents: list[dict[str, Any]] = []
        self.interactions = 0
        self.fail: set[tuple[str, str]] = set()
        self.unconfigured_channels = False
        # Entities that exist but the caller cannot read (the real API answers 403 for them too).
        self.hidden_entities: set[str] = set()

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> Any:
        parts = urlsplit(url)
        path = unquote(parts.path)
        self.requests.append((method, path))
        self.headers_seen.append(headers)
        data = json.loads(body.decode("utf-8")) if body else None
        self.bodies.append((method, path, data))
        if (method, path) in self.fail:
            return seed.ApiResponse(500, {}, None)
        return self._route(method, path, data)

    def _route(self, method: str, path: str, data: Any) -> Any:
        r = seed.ApiResponse
        tag = {"ETag": '"e1"'}
        domains = "/api/v1/admin/platform/domains"
        if path == domains and method == "POST":
            self.domains[data["domain_id"]] = dict(data)
            return r(201, tag, data)
        if path.startswith(domains + "/"):
            rest = path[len(domains) + 1 :]
            if rest.endswith("/retire") and method == "POST":
                self.domains[rest[: -len("/retire")]]["status"] = "retired"
                return r(200, tag, {})
            doc = self.domains.get(rest)
            return r(200, tag, doc) if doc else r(404)
        entities = "/api/v1/catalog/entities"
        if path == entities and method == "POST":
            if data["id"] in self.entities:
                return r(409, {}, {"code": "conflict"})
            self.entities[data["id"]] = dict(data)
            return r(201, tag, data)
        if path.startswith(entities + "/"):
            rest = path[len(entities) + 1 :]
            if rest.endswith("/deprecate") and method == "POST":
                self.entities[rest[: -len("/deprecate")]]["lifecycle_status"] = "deprecated"
                return r(200, tag, {})
            doc = self.entities.get(rest)
            # Like the real API: a missing (or out-of-scope) entity is 403, never 404.
            if doc is None or rest in self.hidden_entities:
                return r(403, {}, {"code": "forbidden"})
            return r(200, tag, doc)
        m = re.fullmatch(r"/api/v1/governance/policy/domains/(.+)/policies(?:/(.+))?", path)
        if m:
            if method == "POST":
                self.policies[data["policy_id"]] = dict(data)
                return r(201, tag, data)
            doc = self.policies.get(m.group(2) or "")
            return r(200, tag, doc) if doc else r(404)
        if path == "/api/v1/admin/system/settings/notifications":
            if method == "PUT":
                self.settings["notifications"] = dict(data)
                return r(200, tag, {})
            stored = 2 if "notifications" in self.settings else None
            return r(200, tag, {"key": "notifications", "stored_revision": stored})
        for kind, store in (("channels", self.channels), ("subscriptions", self.subscriptions)):
            base = f"/api/v1/admin/notifications/{kind}"
            if path == base and method == "POST":
                if kind == "channels" and self.unconfigured_channels:
                    return r(409, {}, {"reason": "notifications_not_configured"})
                key = data["channel_id" if kind == "channels" else "subscription_id"]
                store[key] = dict(data)
                return r(201, tag, data)
            if path.startswith(base + "/"):
                key = path[len(base) + 1 :]
                if method == "DELETE":
                    return r(204) if store.pop(key, None) else r(404)
                doc = store.get(key)
                return r(200, tag, doc) if doc else r(404)
        if re.fullmatch(r"/api/v1/actions/domains/.+/intents", path):
            return r(200, {}, {"items": self.intents, "next_cursor": None})
        if re.fullmatch(r"/api/v1/domains/.+/interactions", path):
            items: list[dict[str, Any]] = [
                {"interaction_id": str(i)} for i in range(self.interactions)
            ]
            return r(200, {}, {"items": items, "next_cursor": None})
        return r(404)

    def writes(self) -> list[tuple[str, str]]:
        return [(m, p) for m, p in self.requests if m != "GET"]


def _args(*extra: str, customer: str | None = CUSTOMER) -> list[str]:
    out = ["--base-url", BASE]
    if customer is not None:
        out += ["--customer-id", customer]
    return [*out, *extra]


def _approved() -> dict[str, str]:
    return {"NS_LIVE_APPROVED": "1"}


def _signin(token_file: str | None, environ: Mapping[str, str]) -> str:
    return TOKEN


def _full_args(tmp_path: Path) -> list[str]:
    return _args(
        "--allowed-host",
        HOST,
        "--endpoint-secret-uri",
        ENDPOINT,
        "--hmac-secret-uri",
        HMAC,
        "--capture-policy-out",
        str(tmp_path / "capture.json"),
    )


def _run_seed(api: FakeApi, argv: list[str], env: Mapping[str, str] | None = None) -> int:
    return seed.main(
        argv, environ=_approved() if env is None else env, transport=api, signin=_signin
    )


def _run_teardown(api: FakeApi, argv: list[str], env: Mapping[str, str] | None = None) -> int:
    return teardown.main(
        argv, environ=_approved() if env is None else env, transport=api, signin=_signin
    )


# --------------------------------------------------------------------------------------- guards


@pytest.mark.parametrize("env", [{}, {"NS_LIVE_APPROVED": "0"}, {"NS_LIVE_APPROVED": "true"}])
def test_both_scripts_refuse_without_exact_live_approval(
    env: dict[str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for run in (_run_seed, _run_teardown):
        api = FakeApi()
        argv = _full_args(tmp_path) if run is _run_seed else _args()
        assert run(api, argv, env) == seed.EXIT_REFUSED
        assert api.requests == []
        assert "NS_LIVE_APPROVED=1" in capsys.readouterr().err


@pytest.mark.parametrize("customer", ["synthco", "", None])
def test_both_scripts_refuse_synthco_and_a_missing_customer(
    customer: str | None, tmp_path: Path
) -> None:
    for run in (_run_seed, _run_teardown):
        api = FakeApi()
        argv = _args(customer=customer)
        if run is _run_seed:
            argv += ["--capture-policy-out", str(tmp_path / "c.json")]
        assert run(api, argv) == seed.EXIT_REFUSED
        assert api.requests == []


def test_a_customer_id_from_the_environment_cannot_be_synthco() -> None:
    api = FakeApi()
    env = {**_approved(), "NS_AUTH_CUSTOMER_ID": "synthco"}
    assert _run_seed(api, ["--base-url", BASE], env) == seed.EXIT_REFUSED
    assert api.requests == []


@pytest.mark.parametrize(
    "url",
    ["http://front.example.invalid", "front.example.invalid", "https://u:p@front.example.invalid"],
)
def test_non_https_or_credentialed_urls_are_refused(url: str) -> None:
    api = FakeApi()
    assert _run_seed(api, ["--base-url", url, "--customer-id", CUSTOMER]) == seed.EXIT_REFUSED
    assert api.requests == []


@pytest.mark.parametrize(
    "extra",
    [
        [
            "--endpoint-secret-uri",
            "https://hooks.example.invalid/x",
        ],  # a URL, not a vault reference
        ["--endpoint-secret-uri", ENDPOINT],  # no hmac reference, no host
        ["--endpoint-secret-uri", ENDPOINT, "--hmac-secret-uri", HMAC],  # no allowed host
        [
            "--endpoint-secret-uri",
            ENDPOINT,
            "--hmac-secret-uri",
            HMAC,
            "--allowed-host",
            "Bad Host",
        ],
        [
            "--endpoint-secret-uri",
            ENDPOINT,
            "--hmac-secret-uri",
            "https://nsvault.vault.azure.net/keys/k",
            "--allowed-host",
            HOST,
        ],
        # a Government vault reference on the Commercial cloud
        [
            "--endpoint-secret-uri",
            "https://nsvault.vault.usgovcloudapi.net/secrets/u",
            "--hmac-secret-uri",
            HMAC,
            "--allowed-host",
            HOST,
        ],
    ],
)
def test_malformed_or_foreign_secret_references_are_refused(
    extra: list[str], tmp_path: Path
) -> None:
    api = FakeApi()
    code = _run_seed(api, _args(*extra, "--capture-policy-out", str(tmp_path / "c.json")))
    assert code == seed.EXIT_REFUSED
    assert api.requests == []


def test_government_uses_the_government_vault_host(tmp_path: Path) -> None:
    api = FakeApi()
    gov = "https://nsvault.vault.usgovcloudapi.net/secrets/"
    argv = _args(
        "--cloud", "government", "--allowed-host", HOST,
        "--endpoint-secret-uri", gov + "u", "--hmac-secret-uri", gov + "h",
        "--capture-policy-out", str(tmp_path / "c.json"),
    )  # fmt: skip
    assert _run_seed(api, argv) == seed.EXIT_OK
    assert next(iter(api.domains)).startswith("government:acme:")


# ----------------------------------------------------------------------------------- seeding


def test_seed_creates_the_domain_objects_through_api_routes_only(tmp_path: Path) -> None:
    api = FakeApi()
    assert _run_seed(api, _full_args(tmp_path)) == seed.EXIT_OK
    domain = f"commercial:{CUSTOMER}:neurosphere:domain:north-star-acceptance"
    assert list(api.domains) == [domain]
    assert all(e["domain_id"] == domain for e in api.entities.values())
    assert {e["entity_type"] for e in api.entities.values()} == {
        "agent",
        "agent_version",
        "grounding_source",
    }
    version = next(e for e in api.entities.values() if e["entity_type"] == "agent_version")
    assert version["lifecycle_status"] == "draft"
    assert "north-star" in next(iter(api.entities.values()))["tags"]
    assert list(api.policies) == ["north-star-pii-in-prompts"]
    assert list(api.channels) == ["north-star-webhook"]
    assert list(api.subscriptions) == ["north-star-steward-violations"]
    # Only public routes: nothing under actions (no approval, no capture change) was written.
    assert not [p for _, p in api.writes() if "/actions/" in p or "capture" in p]
    assert not [p for _, p in api.writes() if "/interaction_capture" in p]


def test_seed_is_idempotent(tmp_path: Path) -> None:
    api = FakeApi()
    assert _run_seed(api, _full_args(tmp_path)) == seed.EXIT_OK
    first = len(api.writes())
    assert first > 0
    assert _run_seed(api, _full_args(tmp_path)) == seed.EXIT_OK
    assert len(api.writes()) == first  # a second run writes nothing


def test_a_catalog_entity_that_exists_but_reads_as_403_is_reported_as_existing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The catalog answers 403 (not 404) for a missing id, so the seed tries the create; a 409 then
    # means the entity was there all along (PRP-66 item 11b: first hosted run).
    api = FakeApi()
    assert _run_seed(api, _full_args(tmp_path)) == seed.EXIT_OK
    api.hidden_entities.update(api.entities)
    capsys.readouterr()
    assert _run_seed(api, _full_args(tmp_path)) == seed.EXIT_OK
    out = capsys.readouterr().out
    assert "failed" not in out
    assert "exists   agent " in out or "exists   agent\n" in out


class _CreateRefusedApi(FakeApi):
    def _route(self, method: str, path: str, data: Any) -> Any:
        if method == "POST" and path == "/api/v1/catalog/entities":
            return seed.ApiResponse(403, {}, {"code": "forbidden"})
        return super()._route(method, path, data)


def test_a_refused_catalog_create_after_a_403_lookup_fails_the_run(tmp_path: Path) -> None:
    api = _CreateRefusedApi()
    assert _run_seed(api, _full_args(tmp_path)) != seed.EXIT_OK
    assert not api.entities


def test_the_webhook_channel_holds_references_never_a_url(tmp_path: Path) -> None:
    api = FakeApi()
    assert _run_seed(api, _full_args(tmp_path)) == seed.EXIT_OK
    channel = api.channels["north-star-webhook"]
    assert channel["kind"] == "webhook"
    assert channel["local_sink"] is False
    assert "local_sink_url" not in channel
    assert channel["endpoint_credential"] == {"kind": "key_vault_secret", "secret_uri": ENDPOINT}
    assert channel["hmac_credential"] == {"kind": "key_vault_secret", "secret_uri": HMAC}
    assert channel["allowed_host"] == HOST
    text = json.dumps(channel)
    assert "http://" not in text
    assert re.findall(r"https?://[^\"]+", text) == [ENDPOINT, HMAC]


def test_without_an_endpoint_reference_the_channel_is_skipped_and_s6_is_open(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    api = FakeApi()
    assert _run_seed(api, _args("--capture-policy-out", str(tmp_path / "c.json"))) == seed.EXIT_OK
    assert api.channels == {} and api.subscriptions == {}
    assert "notifications" not in api.settings
    out = capsys.readouterr().out
    assert "skipped" in out and "S6" in out and "OPEN" in out


def test_a_stored_notifications_setting_is_never_replaced(tmp_path: Path) -> None:
    api = FakeApi()
    api.settings["notifications"] = {"stored": True}
    assert _run_seed(api, _full_args(tmp_path)) == seed.EXIT_OK
    assert api.settings["notifications"] == {"stored": True}
    assert ("PUT", "/api/v1/admin/system/settings/notifications") not in api.requests


def test_the_allow_list_is_stored_once_when_nothing_is_stored(tmp_path: Path) -> None:
    api = FakeApi()
    assert _run_seed(api, _full_args(tmp_path)) == seed.EXIT_OK
    assert api.settings["notifications"]["notifications"] == {"egress_allowed_hosts": [HOST]}


def test_a_not_configured_channel_is_blocked_not_failed(tmp_path: Path) -> None:
    api = FakeApi()
    api.unconfigured_channels = True
    assert _run_seed(api, _full_args(tmp_path)) == seed.EXIT_BLOCKED
    assert api.subscriptions == {}


def test_the_capture_policy_is_proposed_in_a_file_and_never_written_to_the_api(
    tmp_path: Path,
) -> None:
    api = FakeApi()
    argv = _full_args(tmp_path)
    assert _run_seed(api, argv) == seed.EXIT_OK
    body = json.loads((tmp_path / "capture.json").read_text(encoding="utf-8"))
    assert body["state"] == "proposed"
    assert body["domain_id"].endswith(":domain:north-star-acceptance")
    assert not [b for _, _, b in api.bodies if isinstance(b, dict) and "capture_policy_id" in b]


def test_the_token_is_never_printed_or_in_a_repr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    api = FakeApi()
    assert _run_seed(api, _full_args(tmp_path)) == seed.EXIT_OK
    assert _run_teardown(api, _args()) == seed.EXIT_OK
    captured = capsys.readouterr()
    assert TOKEN not in captured.out + captured.err
    assert TOKEN not in repr(seed.Client(BASE, TOKEN, api))
    # The bearer header does reach the API (that is its purpose).
    assert any(h.get("Authorization") == "Bearer " + TOKEN for h in api.headers_seen)


def test_a_failed_step_fails_the_run(tmp_path: Path) -> None:
    api = FakeApi()
    api.fail.add(("POST", "/api/v1/catalog/entities"))
    assert _run_seed(api, _full_args(tmp_path)) == seed.EXIT_FAILED


def test_the_world_validates_against_the_contract_models() -> None:
    contracts = pytest.importorskip("neurosphere_contracts.admin.v1.domain_definition")
    from neurosphere_contracts.catalog.v1 import agent, agent_version, grounding_source
    from neurosphere_contracts.interactions.v1.capture_policy import CapturePolicy
    from neurosphere_contracts.notifications.v1.notification_channel import NotificationChannel
    from neurosphere_contracts.notifications.v1.notification_subscription import (
        NotificationSubscription,
    )

    world = seed.build_hosted_world(
        "commercial",
        CUSTOMER,
        allowed_host=HOST,
        endpoint_secret_uri=ENDPOINT,
        hmac_secret_uri=HMAC,
        detector_set_version="2026-09-01",
    )
    assert world.channel is not None and world.subscription is not None
    contracts.DomainDefinition.model_validate(world.domain)
    agent.Agent.model_validate(world.agent)
    agent_version.AgentVersion.model_validate(world.agent_version)
    grounding_source.GroundingSource.model_validate(world.data_asset)
    NotificationChannel.model_validate(world.channel)
    NotificationSubscription.model_validate(world.subscription)
    assert CapturePolicy.model_validate(world.capture_policy).state == "proposed"


def test_neither_script_carries_a_url_literal() -> None:
    for name in ("north_star_seed.py", "north_star_teardown.py"):
        text = (GATES / name).read_text(encoding="utf-8")
        assert re.findall(r"https?://[A-Za-z0-9]", text) == [], name


def test_the_scripts_never_open_a_store_or_the_hosted_seed() -> None:
    for name in ("north_star_seed.py", "north_star_teardown.py"):
        text = (GATES / name).read_text(encoding="utf-8")
        for banned in ("CosmosClient", "BlobServiceClient", "azure.cosmos", "hosted_demo_seed"):
            assert banned not in text, (name, banned)


# ---------------------------------------------------------------------------------- teardown


def _seeded(tmp_path: Path) -> FakeApi:
    api = FakeApi()
    assert _run_seed(api, _full_args(tmp_path)) == seed.EXIT_OK
    api.intents = [
        {"intent": {"action_kind": "capture_policy_change"}},
        {"intent": {"action_kind": "agent_version_approve"}},
    ]
    api.interactions = 3
    return api


def test_teardown_removes_everything_it_can_and_reports_the_rest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    api = _seeded(tmp_path)
    capsys.readouterr()
    assert _run_teardown(api, _args()) == seed.EXIT_OK
    assert api.channels == {} and api.subscriptions == {}
    assert {e["lifecycle_status"] for e in api.entities.values()} == {"deprecated"}
    assert next(iter(api.domains.values()))["status"] == "retired"
    out = capsys.readouterr().out
    assert "NOT REMOVED" in out
    for kept in ("policy", "action-intents", "interactions", "audit"):
        assert re.search(rf"^kept\s+{kept}\b", out, re.MULTILINE), kept
    assert "capture_policy_change proposals: 1" in out
    assert "3 captured" in out
    # A policy was seeded as a draft and is still there: reported, never silently dropped.
    assert "north-star-pii-in-prompts" in api.policies


def test_teardown_is_idempotent(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    api = _seeded(tmp_path)
    assert _run_teardown(api, _args()) == seed.EXIT_OK
    writes = len(api.writes())
    capsys.readouterr()
    assert _run_teardown(api, _args()) == seed.EXIT_OK
    assert len(api.writes()) == writes
    out = capsys.readouterr().out
    assert re.search(r"^absent\s+channel", out, re.MULTILINE)
    assert re.search(r"^retired\s+domain\s+\(already retired\)", out, re.MULTILINE)


def test_teardown_only_names_ids_inside_the_test_domain(tmp_path: Path) -> None:
    api = _seeded(tmp_path)
    before = len(api.requests)
    assert _run_teardown(api, _args()) == seed.EXIT_OK
    for method, path in api.requests[before:]:
        assert "north-star" in path, (method, path)
        assert ":synthco:" not in path


def test_a_failed_removal_fails_the_run_and_keeps_the_domain(tmp_path: Path) -> None:
    api = _seeded(tmp_path)
    api.fail.add(("DELETE", "/api/v1/admin/notifications/channels/north-star-webhook"))
    assert _run_teardown(api, _args()) == seed.EXIT_FAILED
    assert next(iter(api.domains.values()))["status"] == "active"
    assert _run_teardown(_resume(api), _args()) == seed.EXIT_OK  # a rerun finishes the job
    assert next(iter(api.domains.values()))["status"] == "retired"


def _resume(api: FakeApi) -> FakeApi:
    api.fail.clear()
    return api


def test_teardown_on_an_empty_environment_removes_nothing(tmp_path: Path) -> None:
    api = FakeApi()
    assert _run_teardown(api, _args()) == seed.EXIT_OK
    assert api.writes() == []


def test_a_lookup_failure_in_the_kept_listing_is_a_failure_not_a_pass() -> None:
    api = FakeApi()
    api.fail.add(
        (
            "GET",
            "/api/v1/actions/domains/commercial:acme:neurosphere:domain:north-star-acceptance/intents",
        )
    )
    assert _run_teardown(api, _args()) == seed.EXIT_FAILED
