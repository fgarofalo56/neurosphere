"""North-star governance world (PRP-109 item 1): offline build, contracts, seed, sink, detectors."""

from __future__ import annotations

import json
import re
import threading
import urllib.request
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest
import yaml
from neurosphere_contracts.admin.v1.system_setting import SystemSetting
from neurosphere_contracts.catalog.v1 import agent, agent_version, grounding_source
from neurosphere_contracts.interactions.v1.capture_policy import CapturePolicy
from neurosphere_contracts.notifications.v1.notification_channel import NotificationChannel
from neurosphere_contracts.notifications.v1.notification_subscription import (
    NotificationSubscription,
)
from neurosphere_contracts.policy.v1.policy_definition import PolicyDefinition
from neurosphere_contracts.telemetry.v1.telemetry_event import TelemetryEvent
from neurosphere_core.classification import (
    CREDENTIAL_CATEGORIES,
    RedactionConfig,
    default_detector_set,
    redact,
)
from neurosphere_core.payload import drop_body_fields

from sandbox.demo.governance import seed
from sandbox.demo.governance.interactions import (
    CLOUDEVENT_TELEMETRY_TYPE,
    generate_interactions,
)
from sandbox.demo.governance.keyfile import KEY_BYTES, ensure_key_file
from sandbox.demo.governance.sink.server import make_server
from sandbox.demo.governance.world import (
    CAPTURE_POLICY_ID,
    NorthStarWorld,
    build_north_star_world,
    dump_world,
)

ROOT = Path(__file__).resolve().parents[2]
GOVERNANCE = ROOT / "sandbox" / "demo" / "governance"
README = (GOVERNANCE / "README.md").read_text(encoding="utf-8")
EVENT_TIME = "2026-12-02T00:00:00Z"


@pytest.fixture(scope="module")
def world() -> NorthStarWorld:
    return build_north_star_world()


# -- the world ---------------------------------------------------------------------------------


def test_two_builds_are_byte_identical(world: NorthStarWorld) -> None:
    assert dump_world(build_north_star_world()) == dump_world(world)
    assert dump_world(build_north_star_world("government")) != dump_world(world)


def test_every_body_validates_against_its_contract_model(world: NorthStarWorld) -> None:
    for model, doc in (
        (agent.Agent, world.agent),
        (agent_version.AgentVersion, world.agent_version),
        (grounding_source.GroundingSource, world.data_asset),
        (PolicyDefinition, world.policy_definition),
        (CapturePolicy, world.capture_policy),
        (NotificationChannel, world.channel),
        (NotificationSubscription, world.subscription),
        (SystemSetting, world.notifications_setting),
        (SystemSetting, world.interaction_capture_setting),
    ):
        model.model_validate(doc)  # type: ignore[attr-defined]


def test_the_cast_matches_the_contract_of_the_prp(world: NorthStarWorld) -> None:
    assert world.agent_version["lifecycle_status"] == "draft"
    assert world.agent_version.get("approval") is None
    assert world.data_asset["sensitivity_categories"] == ["pii"]
    kinds = {rule["kind"]: rule for rule in world.policy_create["rules"]}
    assert set(kinds) == {"content_rule", "data_sensitivity_access"}
    assert set(kinds["content_rule"]["params"]["detected_categories"]) == {
        "us_ssn",
        "email_address",
    }
    assert world.policy_create["mode"] == "audit"
    assert world.channel["local_sink"] is True
    assert world.channel["kind"] == "webhook"
    assert world.subscription["audience_roles"] == ["domain_steward"]
    assert world.subscription["event_classes"] == ["policy_violation_opened"]


def test_sink_url_is_the_compose_service_never_localhost(world: NorthStarWorld) -> None:
    assert world.sink_url == "http://notification-sink:8099/deliveries"
    assert world.channel["allowed_host"] == "notification-sink"
    assert "localhost" not in json.dumps(dump_world(world))


def test_capture_policy_is_never_active(world: NorthStarWorld) -> None:
    capture = world.capture_policy
    assert capture["capture_policy_id"] == CAPTURE_POLICY_ID
    assert capture["state"] == "proposed"
    for forbidden in ("approved_intent_id", "approved_audit_id", "effective_from"):
        assert forbidden not in capture
    assert set(capture["parts"]) == {"prompt", "response"}
    assert capture["source_ids"] == [world.ids["source"]]


def test_ids_are_stable_and_documented_in_the_readme(world: NorthStarWorld) -> None:
    assert world.ids["agent"] == "commercial:synthco:sandbox:agent:north-star-assistant"
    assert (
        world.ids["agent_version"]
        == "commercial:synthco:sandbox:agent_version:north-star-assistant-v1"
    )
    assert world.ids["domain"] == "commercial:synthco:sandbox:domain:support"
    for name, value in world.ids.items():
        assert f"`{value}`" in README, f"{name} is not in the README id table"


def test_policy_body_is_what_the_api_route_accepts(world: NorthStarWorld) -> None:
    from neurosphere_api.governance.policy.models import PolicyCreateBody

    body = PolicyCreateBody.model_validate(world.policy_create)
    assert body.policy_id == "north-star-pii-in-prompts"


# -- generated interactions ----------------------------------------------------------------------


def test_interactions_are_deterministic_and_shaped_for_the_edge(world: NorthStarWorld) -> None:
    first = generate_interactions(world, seed=7, count=3, event_time=EVENT_TIME)
    again = generate_interactions(world, seed=7, count=3, event_time=EVENT_TIME)
    other = generate_interactions(world, seed=8, count=3, event_time=EVENT_TIME)
    assert first.events == again.events
    assert first.events != other.events
    assert len(first.events) == 3 == len(first.values)
    for event in first.events:
        assert event["specversion"] == "1.0"
        assert event["type"] == CLOUDEVENT_TELEMETRY_TYPE
        data = event["data"]
        assert data["domain_id"] == world.domain_id
        assert data["canonical_agent_id"] == world.agent_id
        # Body fields are removed by the edge before validation; the rest must be a telemetry event.
        stripped, dropped = drop_body_fields(dict(data))
        assert sum(dropped.values()) == 2
        TelemetryEvent.model_validate({**stripped, "ingestion_time": EVENT_TIME})
    assert "ssn=" not in repr(first.values[0])
    with pytest.raises(ValueError, match="count"):
        generate_interactions(world, seed=1, count=0, event_time=EVENT_TIME)


def test_every_generated_value_is_detected_and_redacted(world: NorthStarWorld) -> None:
    generated = generate_interactions(world, seed=11, count=12, event_time=EVENT_TIME)
    detectors = default_detector_set()
    config = RedactionConfig()
    for event, found in zip(generated.events, generated.values, strict=True):
        prompt = redact(
            event["data"]["prompt"], part="prompt", config=config, detector_set=detectors
        )
        response = redact(
            event["data"]["response"], part="response", config=config, detector_set=detectors
        )
        assert not hasattr(prompt, "reason") and not hasattr(response, "reason")
        prompt_categories = {f.category for f in prompt.findings}  # type: ignore[union-attr]
        response_categories = {f.category for f in response.findings}  # type: ignore[union-attr]
        assert {"us_ssn", "email_address"} <= prompt_categories
        assert "email_address" in response_categories
        assert response_categories & set(CREDENTIAL_CATEGORIES)
        for text in (prompt.text, response.text):  # type: ignore[union-attr]
            for value in found.all():
                assert value not in text


def test_no_committed_string_is_identifier_or_credential_shaped() -> None:
    detectors = default_detector_set()
    config = RedactionConfig()
    files = [
        *(p for p in GOVERNANCE.rglob("*") if p.suffix in {".py", ".md"}),
        Path(__file__),
    ]
    assert len(files) >= 8
    for path in files:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            result = redact(line, part="prompt", config=config, detector_set=detectors)
            findings = getattr(result, "findings", ())
            # Loopback addresses (127.0.0.1) are documented on purpose; nothing else may match.
            hits = {f.category for f in findings} - {"ip_address"}
            assert not hits, f"{path.name}:{number} matches {sorted(hits)}"


# -- the seed ------------------------------------------------------------------------------------


class FakeApi:
    """An in-memory API: stores what the seed POSTs and answers GETs from it."""

    def __init__(self, *, settings_routes: bool) -> None:
        self.settings_routes = settings_routes
        self.stored: dict[str, Any] = {}
        self.calls: list[tuple[str, str]] = []

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> seed.ApiResponse:
        path = unquote(url.split("127.0.0.1:8000", 1)[1])
        self.calls.append((method, path))
        assert path == "/healthz" or headers["Authorization"].startswith("Bearer ")
        if "/admin/system/settings/" in path:
            if not self.settings_routes:
                return seed.ApiResponse(422, {}, {"reason": "unknown_setting_key"})
            if method == "GET":
                return seed.ApiResponse(200, {"ETag": '"x"'} if path in self.stored else {}, {})
            self.stored[path] = json.loads(body or b"{}")
            return seed.ApiResponse(200, {}, {})
        if method == "GET":
            return seed.ApiResponse(200 if path in self.stored else 404, {}, {})
        doc = json.loads(body or b"{}")
        if path.endswith("/channels") and not self.settings_routes:
            return seed.ApiResponse(409, {}, {"reason": "notifications_not_configured"})
        ident = (
            doc.get("id") or doc.get("policy_id") or doc.get("subscription_id") or doc["channel_id"]
        )
        self.stored[f"{path}/{ident}"] = doc
        return seed.ApiResponse(201, {}, doc)


def _run(api: FakeApi, environ: Mapping[str, str], *extra: str) -> int:
    return seed.main(
        ["seed", *extra],
        environ=environ,
        transport=api,
        signin=lambda _file, _env: "t" * 8,
    )


LOCAL = {"NS_ENV": "local"}


@pytest.mark.parametrize("environ", [{}, {"NS_ENV": "prod"}, {"NS_ENV": "Local"}, {"NS_ENV": ""}])
def test_seed_refuses_without_ns_env_local(environ: dict[str, str]) -> None:
    api = FakeApi(settings_routes=True)
    assert _run(api, environ) == seed.EXIT_REFUSED
    assert api.calls == []  # nothing was contacted


def test_seed_refuses_a_non_loopback_or_localhost_url() -> None:
    api = FakeApi(settings_routes=True)
    for url in ("http://localhost:8000", "http://10.0.0.5:8000", "https://127.0.0.1:8000"):
        assert _run(api, LOCAL, "--base-url", url) == seed.EXIT_REFUSED
    assert api.calls == []


def test_seed_is_idempotent_and_writes_only_through_routes(world: NorthStarWorld) -> None:
    api = FakeApi(settings_routes=True)
    assert _run(api, LOCAL) == seed.EXIT_OK
    created = [c for c in api.calls if c[0] in {"POST", "PUT"}]
    assert len(created) == 8  # two settings, three entities, policy, channel, subscription
    api.calls.clear()
    assert _run(api, LOCAL) == seed.EXIT_OK
    assert [c for c in api.calls if c[0] in {"POST", "PUT"}] == []
    assert all(p.startswith("/api/v1/") for _, p in api.calls)
    # The capture policy is never written by the seed (item 4 proposes it through an action).
    assert not any("capture-polic" in p or "capture_polic" in p for _, p in api.calls)
    assert not any(isinstance(v, dict) and v.get("state") == "active" for v in api.stored.values())
    assert world.ids["agent"] in " ".join(api.stored)


def test_seed_reports_the_stored_setting_constraint_as_blocked() -> None:
    api = FakeApi(settings_routes=False)
    assert _run(api, LOCAL) == seed.EXIT_BLOCKED
    written = {path for method, path in api.calls if method == "POST"}
    assert any(p.endswith("/policies") for p in written)
    assert any("/catalog/entities" in p for p in written)


def test_check_reports_missing_until_seeded() -> None:
    api = FakeApi(settings_routes=True)

    def check() -> int:
        return seed.main(
            ["check", "--sink-url", "http://127.0.0.1:8000"],
            environ=LOCAL,
            transport=api,
            signin=lambda _file, _env: "t" * 8,
        )

    assert check() == seed.EXIT_FAILED
    assert _run(api, LOCAL) == seed.EXIT_OK
    assert check() == seed.EXIT_FAILED  # the fake serves no /healthz: the sink reads as missing
    api.stored["/healthz"] = {}
    assert check() == seed.EXIT_OK


# -- the sink ------------------------------------------------------------------------------------


@pytest.fixture
def sink(tmp_path: Path) -> Iterator[tuple[str, Path]]:
    server = make_server(tmp_path / "deliveries", "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", tmp_path / "deliveries"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_sink_round_trip_writes_one_file_per_delivery(sink: tuple[str, Path]) -> None:
    base, directory = sink
    payload = {"event_class": "policy_violation_opened", "violation_id": "v-1"}
    request = urllib.request.Request(  # noqa: S310 - loopback test server
        base + "/deliveries",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + "x" * 12,
            "X-NS-Signature": "sig",
        },
    )
    with urllib.request.urlopen(request, timeout=10) as reply:  # noqa: S310 - loopback test server
        assert reply.status == 202
    files = sorted(directory.glob("*.json"))
    assert len(files) == 1
    record = json.loads(files[0].read_text(encoding="utf-8"))
    assert record["json"] == payload
    assert record["path"] == "/deliveries"
    assert "authorization" not in record["headers"]
    assert record["headers"]["x-ns-signature"] == "sig"
    assert "x" * 12 not in files[0].read_text(encoding="utf-8")
    with urllib.request.urlopen(base + "/deliveries", timeout=10) as listing:  # noqa: S310
        body = json.loads(listing.read())
    assert body["count"] == 1 and body["items"][0]["json"] == payload
    with urllib.request.urlopen(base + "/healthz", timeout=10) as health:  # noqa: S310
        assert json.loads(health.read()) == {"status": "ok"}


# -- the key file --------------------------------------------------------------------------------


def test_key_file_is_created_once_and_only_under_temp(tmp_path: Path) -> None:
    (tmp_path / "temp").mkdir()
    target = Path("temp") / "north-star" / "interaction.key"
    assert ensure_key_file(target, root=tmp_path) is True
    first = (tmp_path / target).read_bytes()
    assert len(first) == KEY_BYTES
    assert ensure_key_file(target, root=tmp_path) is False
    assert (tmp_path / target).read_bytes() == first
    with pytest.raises(ValueError, match="temp"):
        ensure_key_file(Path("elsewhere") / "interaction.key", root=tmp_path)


# -- compose and Make ----------------------------------------------------------------------------


def test_compose_sink_is_profile_gated_and_loopback_bound() -> None:
    doc = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    sink_service = doc["services"]["notification-sink"]
    assert sink_service["profiles"] == ["governance"]
    assert sink_service["ports"] == ["127.0.0.1:8099:8099"]
    assert not re.search(r"0\.0\.0\.0:\d", json.dumps(sink_service["ports"]))
    assert all(
        v.endswith(":ro") or v.startswith("north-star-deliveries:") for v in sink_service["volumes"]
    )
    assert "north-star-deliveries" in doc["volumes"]
    assert sink_service["networks"] == ["default", "isolated"]  # the workers' network is internal


def test_make_targets_exist_and_use_the_governance_profile() -> None:
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    for target in ("north-star-up", "north-star-check", "north-star-down"):
        assert re.search(rf"^{target}:", text, re.MULTILINE), target
    up = text[text.index("north-star-up:") : text.index("north-star-check:")]
    assert "--profile governance" in up
    assert "NS_GOVPOLICY_ENABLED=true" in up or "NORTH_STAR_ENV" in up
    assert "demo-up" in up and "governance.seed seed" in up and "governance.keyfile" in up
    env_line = next(line for line in text.splitlines() if line.startswith("NORTH_STAR_ENV"))
    assert "NS_GOVPOLICY_ENABLED=true" in env_line
    assert "NS_PLATFORM_CONTROL_ENABLED=true" in env_line
    assert "NS_INTERACTION_LOCAL_KEY_FILE=" in env_line
    assert "localhost" not in env_line
