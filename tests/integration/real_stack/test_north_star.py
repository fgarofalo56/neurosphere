"""PRP-109 item 4: the north-star governance scenario, end to end on the compose emulators.

Needs the compose emulators ALREADY running (Cosmos 127.0.0.1:8081, Event Hubs 5672, Azurite 10000);
never starts or stops compose. Run: ``MSYS_NO_PATHCONV=1 uv run pytest -q -m integration
tests/integration/real_stack/test_north_star.py -p no:randomly``.

What runs where: the API (``create_app`` + ``configure_ingest_from_settings`` + ``compose_app``;
only the token validator is a stand-in) and the ``ingestion``, ``projections``, ``actions``,
``policy_eval`` and ``notifications`` worker roles run IN THIS PROCESS against a throwaway Cosmos
database. Every identity (steward A the maker, steward B the checker, an admin, an investigator, an
auditor) is a stand-in token over a policy written to the Cosmos policy container, so the API and
the workers' permission rechecks read the same grants. Everything the scenario does goes through
public routes: settings, catalog, policy, notification, action, approval, interaction, audit and
trail routes, plus the ingest edge. The sink is item 1's stdlib receiver on an ephemeral
127.0.0.1 port. Synthetic data only: the SSN, e-mail address and credential-shaped string are
generated at run time (``sandbox.demo.governance``) and must appear nowhere (criterion 3).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final
from urllib.parse import quote

import httpx
import pytest
from neurosphere_api.mcp.server.tools import MCP_TOOL_NAMES
from neurosphere_core.actions.platform_control import (
    capture_change_diff,
    capture_change_target,
    capture_change_target_version,
)
from neurosphere_core.audit import make_subject
from neurosphere_core.auth.jwt import JwtValidator
from neurosphere_core.auth.scope import Role, customer_control_domain_id
from neurosphere_core.clients import ClientLifetime, create_cosmos_client
from neurosphere_core.copilot.tools.copilot_registry import COPILOT_TOOL_NAMES
from neurosphere_core.governance.policy import violation_canonical_id
from neurosphere_core.interactions import CapturePolicyStage, interaction_pointer
from neurosphere_core.stores import ensure_local_containers
from neurosphere_workers.runtime.factories import RuntimeConfig

from integration.ingestion.support import (
    Producer,
    azurite_connection_string,
    push_cloudevents,
    write_producers_file,
)
from integration.workers_runtime.support import (
    EVENTHUBS_CONNECTION,
    WORKER_OBJECT_ID,
)
from sandbox.demo.governance.interactions import GeneratedInteractions, generate_interactions
from sandbox.demo.governance.world import NorthStarWorld, build_north_star_world

from .conftest import real_stack_tenant
from .fixtures.north_star.flows import evidence_refs, idem, intents_path, maker_checker
from .fixtures.north_star.harness import (
    CLOUD,
    CUSTOMER,
    ApiHandle,
    Caller,
    SinkHandle,
    Who,
    new_object_id,
    running_api,
    start_roles,
    start_sink,
    wait_for,
    write_policies,
)
from .fixtures.north_star.sweep import (
    HubScan,
    Sweep,
    Values,
    audit_hits,
    container_text,
    cosmos_container_text,
    openapi_text,
    scan_hub,
    siem_text,
    sink_text,
)

pytestmark = pytest.mark.integration

ENDPOINT: Final = "http://127.0.0.1:8081"
Doc = dict[str, Any]
ROLES: Final = ("ingestion", "projections", "actions", "notifications")
#: Names that would expose captured content to the copilot or MCP (GD-3).
_CONTENT_TOOL: Final = re.compile(r"content|interaction|prompt|response|transcript|export", re.I)
CONTENT_CONTAINER: Final = "ns-interaction-content"
INTERACTION_COUNT: Final = 3
#: A channel host must be a DNS name (an IP literal fails the contract pattern); the URL the sink
#: answers on stays the ephemeral 127.0.0.1 one, which the local-sink path compares exactly.
SINK_HOST_NAME: Final = "localhost"


def _q(value: str) -> str:
    return quote(value, safe=":")


@pytest.fixture
def stack_env(
    monkeypatch: pytest.MonkeyPatch, emulator_env: None, tmp_path: Path
) -> dict[str, str]:
    run = uuid.uuid4().hex[:8]
    key_file = tmp_path / "interaction.key"
    key_file.write_bytes(os.urandom(32))
    env = {
        "NS_COSMOS_ENDPOINT": ENDPOINT,
        "NS_EVENTHUBS_CONNECTION_STRING": EVENTHUBS_CONNECTION,
        "NS_BLOB_CONNECTION_STRING": azurite_connection_string(),
        "NS_STORE_DATABASE": f"it_ns_{run}",
        "NS_INGESTION_CHECKPOINT_CONTAINER": f"ns-ckpt-{run}",
        "NS_INGESTION_MAX_WAIT_SECONDS": "1",
        "NS_ARCHIVE_CONTAINER": f"ns-arch-{run}",
        "NS_QUARANTINE_CONTAINER": f"ns-quar-{run}",
        "NS_AUTH_CUSTOMER_ID": CUSTOMER,
        "NS_WORKER_TENANT_ID": real_stack_tenant(),
        "NS_WORKER_OBJECT_ID": WORKER_OBJECT_ID,
        "NS_WORKER_POLL_SECONDS": "1",
        "NS_WORKER_HEALTH_PORT": "0",
        "NS_SEARCH_PROVIDER": "fixture",
        "NS_SEARCH_REFRESH_SECONDS": "5",
        "NS_GOVPOLICY_ENABLED": "true",
        "NS_PLATFORM_CONTROL_ENABLED": "true",
        "NS_INTERACTION_LOCAL_KEY_FILE": str(key_file),
        "NS_INTERACTION_CONTENT_CONTAINER": CONTENT_CONTAINER,
    }
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    for name in ("NS_CLOUD", "NS_AUTH_PSEUDONYM_KEY", "NS_AUTH_PSEUDONYM_KEY_REFERENCE"):
        monkeypatch.delenv(name, raising=False)
    return env


# -- the scenario ------------------------------------------------------------------------------


async def test_north_star_scenario(
    stack_env: dict[str, str],
    stand_in_validator: JwtValidator,
    stand_in_token: Callable[..., dict[str, str]],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    world = build_north_star_world(CLOUD, CUSTOMER)
    domain = world.domain_id
    control = customer_control_domain_id(CLOUD, CUSTOMER)
    seed = secrets.randbelow(900_000) + 1
    generated = generate_interactions(
        world, seed=seed, count=INTERACTION_COUNT, event_time=_now_stamp()
    )

    people = {
        "steward_a": Who("steward-a", new_object_id(), ((Role.DOMAIN_STEWARD, (domain,)),)),
        "steward_b": Who("steward-b", new_object_id(), ((Role.DOMAIN_STEWARD, (domain,)),)),
        "admin": Who("admin", new_object_id(), ((Role.ADMIN, (domain, control)),)),
        "investigator": Who(
            "investigator", new_object_id(), ((Role.INTERACTION_INVESTIGATOR, (domain,)),)
        ),
        "auditor": Who("auditor", new_object_id(), ((Role.SECURITY_AUDITOR, (domain,)),)),
    }
    producer = Producer("p-north-star", CUSTOMER, CLOUD, {world.ids["source"]: "gateway"})
    producers_file = write_producers_file(tmp_path, [producer])
    sink = start_sink(tmp_path / "sink")
    cfg = RuntimeConfig.from_env()
    roles = None
    try:
        async with ClientLifetime() as lifetime:
            cosmos = create_cosmos_client(cfg.settings, lifetime=lifetime)
            try:
                await ensure_local_containers(cosmos, cfg.settings, database=cfg.store.database)
                await write_policies(cosmos, cfg, people.values(), domain, control)

                # Phase A: stored settings and the world, through public routes as admin/steward.
                async with running_api(stand_in_validator, producers_file) as api:
                    callers = {
                        name: Caller(api.client, stand_in_token(who.object_id), name)
                        for name, who in people.items()
                    }
                    await _setup_settings(callers["admin"], world, sink.url)
                    await _register_world(callers, world, sink.url)

                # Phase B: a fresh composition applies the stored settings (they apply at start).
                roles = start_roles(cfg, ROLES)
                async with running_api(stand_in_validator, producers_file) as api:
                    callers = {
                        name: Caller(api.client, stand_in_token(who.object_id), name)
                        for name, who in people.items()
                    }
                    await _scenario(
                        api,
                        callers,
                        world,
                        generated,
                        producer,
                        sink,
                        stack_env,
                        cfg,
                        cosmos,
                        caplog,
                        seed,
                    )
            finally:
                with contextlib.suppress(Exception):
                    await cosmos.delete_database(cfg.store.database)
    finally:
        if roles is not None:
            await roles.stop()
        sink.stop()


def _now_stamp() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# -- setup (phase A) -----------------------------------------------------------------------------


async def _setup_settings(admin: Caller, world: NorthStarWorld, sink_url: str) -> None:
    host = SINK_HOST_NAME
    notifications = json.loads(json.dumps(world.notifications_setting))
    notifications["notifications"]["egress_allowed_hosts"] = [host]
    for key, body in (
        ("notifications", notifications),
        ("interaction_capture", world.interaction_capture_setting),
    ):
        written = await admin.put(f"/api/v1/admin/system/settings/{key}", body, if_match='"absent"')
        assert written.status_code in (200, 201), (key, written.status_code, written.text)


async def _register_world(callers: dict[str, Caller], world: NorthStarWorld, sink_url: str) -> None:
    steward, admin = callers["steward_a"], callers["admin"]
    for doc in (world.agent, world.agent_version, world.data_asset):
        made = await steward.post("/api/v1/catalog/entities", doc)
        assert made.status_code in (200, 201), (doc["id"], made.status_code, made.text)
    policies = f"/api/v1/governance/policy/domains/{_q(world.domain_id)}/policies"
    made = await steward.post(policies, world.policy_create)
    assert made.status_code == 201, (made.status_code, made.text)
    channel = {
        **world.channel,
        "allowed_host": SINK_HOST_NAME,
        "local_sink_url": sink_url,
    }
    made = await admin.post("/api/v1/admin/notifications/channels", channel)
    assert made.status_code in (200, 201), (made.status_code, made.text)
    made = await admin.post("/api/v1/admin/notifications/subscriptions", world.subscription)
    assert made.status_code in (200, 201), (made.status_code, made.text)


# -- the ten steps (phase B) ---------------------------------------------------------------------


def _json(response: httpx.Response, *, status: int = 200, what: str = "") -> Any:
    assert response.status_code == status, (what, response.status_code, response.text)
    return response.json()


async def _scenario(
    api: ApiHandle,
    callers: dict[str, Caller],
    world: NorthStarWorld,
    generated: GeneratedInteractions,
    producer: Producer,
    sink: SinkHandle,
    env: dict[str, str],
    cfg: RuntimeConfig,
    cosmos: Any,
    caplog: pytest.LogCaptureFixture,
    seed: int,
) -> None:
    a, b = callers["steward_a"], callers["steward_b"]
    auditor, investigator = callers["auditor"], callers["investigator"]
    domain, version_id = world.domain_id, world.agent_version_id
    values = Values.of(generated)
    entity = f"/api/v1/catalog/entities/{_q(version_id)}"
    approvals = f"/api/v1/catalog/approvals/domains/{_q(domain)}/agent-versions/{_q(version_id)}"
    steps: list[str] = []

    def passed(step: str) -> None:
        steps.append(step)
        print(f"STEP {step}: PASS")

    # -- the governed switches: capture policy (propose, activate) and policy publication
    capture_id = str(world.capture_policy["capture_policy_id"])
    target = capture_change_target(CLOUD, CUSTOMER, capture_id)
    stages: list[tuple[CapturePolicyStage, int, Doc | None]] = [
        ("propose", 0, world.capture_policy),
        ("activate", 1, None),
    ]
    for stage, base, policy in stages:
        drafted = await a.post(
            intents_path(domain),
            {
                "action_kind": "capture_policy_change",
                "target": target.model_dump(mode="json"),
                "target_version": capture_change_target_version(base),
                "proposed_diff": capture_change_diff(stage, base, policy).model_dump(
                    mode="json", by_alias=True, exclude_none=True
                ),
                "evidence": [],
                "idempotency_key": idem(f"capture-{stage}"),
            },
        )
        view = _json(drafted, status=201, what=f"draft capture {stage}")
        await maker_checker(a, b, domain, view, what=f"capture_policy_change {stage}")
    gov = f"/api/v1/governance/policy/domains/{_q(domain)}"
    policies = f"{gov}/policies"
    published = await a.post(
        f"{policies}/{world.ids['policy']}/publish", {"version": 1, "idempotency_key": idem("pub")}
    )
    view = _json(published, status=201, what="draft policy publish")
    await maker_checker(a, b, domain, view, what="governance_policy_publish")
    stored_policy = _json(await b.get(f"{policies}/{world.ids['policy']}"), what="policy")
    assert stored_policy["policy"]["status"] == "published", stored_policy

    # -- S1: a draft AgentVersion of the synthetic agent is registered --
    registered = _json(await b.get(entity), what="S1 read the agent version")
    assert registered["entity_type"] == "agent_version", registered
    assert registered["lifecycle_status"] == "draft", registered["lifecycle_status"]
    assert (registered.get("approval") or {}).get("state") in (None, "not_required"), registered
    passed("S1 draft AgentVersion registered")

    # -- S2: approved by steward B after steward A's self-approval is refused --
    submit = await a.post(f"{approvals}/submit", {"idempotency_key": idem("approve")})
    view = _json(submit, status=201, what="S2 submit")
    assert view["intent"]["action_kind"] == "agent_version_approve", view["intent"]
    done = await maker_checker(a, b, domain, view, what="agent_version_approve")
    assert (done.get("execution") or {}).get("verify_matched") is True, done
    status = _json(await b.get(approvals), what="S2 approval status")
    assert status["approval"]["state"] == "approved", status
    passed("S2 agent_version_approve (self-approval refused, B approved, read-back approved)")

    # -- S3: interactions through the ingest edge are captured under the activated policy
    pushed = await push_cloudevents(api.client, producer, generated.events)
    assert pushed.accepted == INTERACTION_COUNT and not pushed.rejected_indexes, pushed
    listing = f"/api/v1/domains/{_q(domain)}/interactions"

    async def captured() -> list[Doc] | None:
        page = _json(await b.get(listing, params={"page_size": 100}), what="S3 list interactions")
        items: list[Doc] = page["items"]
        return items if len(items) >= INTERACTION_COUNT else None

    records: list[Doc] = await wait_for(captured, "the interactions to be captured", limit_s=90.0)
    assert len(records) == INTERACTION_COUNT, len(records)
    assert {r["capture_policy_id"] for r in records} == {capture_id}, records
    assert {r["capture_policy_version"] for r in records} == {2}, records  # propose=1, activate=2
    interaction_ids = sorted(r["interaction_id"] for r in records)
    passed(f"S3 {len(records)} interactions captured under {capture_id}")

    # -- S4: findings for the synthetic identifiers, and the payload_ref categories
    for record in records:
        found = {f["category"] for f in record.get("findings_summary", [])}
        assert {"us_ssn", "email_address"} <= found, (record["interaction_id"], found)
        assert len(found) >= 3, (record["interaction_id"], found)  # plus the credential category
        assert record["redaction_state"] == "redacted", record["redaction_state"]
    scan = HubScan(values, f"ns-north-star-{seed}-")
    await scan_hub(scan)
    assert len(scan.mine) >= INTERACTION_COUNT, (len(scan.mine), scan.scanned)
    for message in scan.mine:
        ref = message.get("payload_ref") or {}
        assert {"us_ssn", "email_address"} <= set(ref.get("detected_categories") or []), ref
        assert ref.get("interaction_id") in interaction_ids, ref
        assert ref.get("capture_policy_id") == capture_id, ref
    passed("S4 findings_summary + payload_ref.detected_categories for every interaction")

    # -- S5: the policy evaluator opens a violation whose evidence names those interactions
    roles = start_roles(cfg, ("policy_eval",))
    violation: Doc
    try:

        async def opened() -> Doc | None:
            listed = _json(
                await b.get(f"{gov}/violations"),
                what="S5 list violations",
            )
            items = [v["violation"] for v in listed["items"] if v["violation"]["status"] == "open"]
            return items[0] if items else None

        try:
            violation = await wait_for(opened, "the evaluator to open a violation", limit_s=120.0)
        except AssertionError:
            status_view = await b.get("/api/v1/governance/policy/status")
            raise AssertionError(
                f"no violation opened; evaluator status {status_view.status_code}: "
                f"{status_view.text[:1500]}; roles {roles.states()}"
            ) from None
    finally:
        await roles.stop()
    refs = {e["ref"] for e in violation["evidence"] if e["evidence_kind"] == "interaction_record"}
    assert set(interaction_ids) <= refs, (sorted(refs), interaction_ids)
    violation_id = str(violation["violation_id"])
    canonical = violation_canonical_id(CLOUD, CUSTOMER, violation_id)
    passed(f"S5 violation {violation_id} opened with the interaction ids as evidence")

    # -- S6: the sink receives policy_violation_opened for the steward subscription
    async def delivered() -> Doc | None:
        for item in sink.deliveries():
            body = item.get("json") or {}
            if body.get("subject", {}).get("canonical_id") == canonical:
                return body
        return None

    notification: Doc = await wait_for(delivered, "the sink delivery", limit_s=90.0)
    assert notification["event_class"] == "policy_violation_opened", notification
    assert notification["domain_id"] == domain, notification
    passed("S6 sink received policy_violation_opened")

    # -- S7: steward A drafts agent_version_suspend from the violation --
    suspend = await a.post(
        f"{approvals}/suspend",
        {
            "idempotency_key": idem("suspend"),
            "reason_code": "policy_violation",
            "evidence": [canonical],
        },
    )
    fix = _json(suspend, status=201, what="S7 draft suspend")
    assert fix["intent"]["action_kind"] == "agent_version_suspend", fix["intent"]
    assert canonical in evidence_refs(fix), evidence_refs(fix)
    passed("S7 agent_version_suspend drafted with the violation id as evidence")

    # -- S8 + S9: steward B approves; the executor applies and verifies --
    fixed = await maker_checker(a, b, domain, fix, what="agent_version_suspend")
    passed("S8 steward B approved the suspension (self-approval refused first)")
    assert (fixed.get("execution") or {}).get("verify_matched") is True, fixed
    status = _json(await b.get(approvals), what="S9 approval status")
    assert status["approval"]["state"] == "suspended", status
    passed("S9 executor applied and verified (verify_matched, read-back suspended)")

    # -- S10: the violation is resolved (and by which path) --
    resolved = await _await_resolved(cfg, b, domain, violation_id)
    resolution = resolved.get("resolution") or {}
    print(f"S10 resolution document: {json.dumps(resolution, sort_keys=True)}")
    assert resolved["status"] == "resolved", resolved["status"]
    assert resolution.get("intent_id") == fix["intent"]["intent_id"], (
        "the violation is resolved but not linked to the suspend intent: "
        f"resolution={json.dumps(resolution, sort_keys=True)}"
    )
    passed("S10 violation resolved with the suspend intent id")

    # -- the trail --
    trail_path = "/api/v1/governance/trail"
    trail_response = await auditor.get(trail_path, params={"violation_id": violation_id})
    trail = _json(trail_response, what="trail")
    assert [s["step"] for s in trail["steps"]] == [
        "registered",
        "approved",
        "captured",
        "classified",
        "violation_opened",
        "notified",
        "fix_proposed",
        "fix_approved",
        "fix_verified",
        "violation_resolved",
    ], trail["steps"]
    assert [s["step"] for s in trail["steps"] if s["status"] != "present"] == [], trail["steps"]
    assert trail["complete"] is True and trail["chain_verified"] is True, trail
    denied = await a.get(trail_path, params={"violation_id": violation_id})
    assert denied.status_code == 403, (denied.status_code, denied.text)
    unknown = await auditor.get(trail_path, params={"violation_id": str(uuid.uuid4())})
    assert unknown.status_code == 404, (unknown.status_code, unknown.text)

    # -- the investigator's audited content read --
    target_id = interaction_ids[0]
    read_path = f"{listing}/{target_id}/content-reads"
    purpose = {"purpose_code": "policy_violation_review", "case_ref": None}
    content = _json(await investigator.post(read_path, purpose), what="content read")
    text = json.dumps(content)
    assert "[[ns-redacted:us_ssn]]" in text, "the placeholder for the SSN is missing"
    assert not values.find(text), values.find(text)
    forbidden = await b.post(read_path, purpose)  # a steward holds no interaction.read
    assert forbidden.status_code in (403, 404), forbidden.status_code
    hits = await audit_hits(auditor, domain)
    reads = [h["record"] for h in hits if h["record"]["operation"] == "interaction.read"]
    assert reads, "the content read left no audit record"
    expected = make_subject(
        f"{CLOUD}:{CUSTOMER}:neurosphere:interaction:{target_id}",
        "interaction",
        state={
            "domain_id": domain,
            "interaction_ids": [target_id],
            "purpose_code": purpose["purpose_code"],
            "case_ref": None,
        },
        snapshot_ref=interaction_pointer(target_id),
    )
    assert any(r["subject"]["state_digest"] == expected.state_digest for r in reads), reads
    passed("trail (10/10 present, chain_verified), 403/404, audited content read")

    # -- GD-3: neither the copilot nor MCP can read captured content --
    for name in (*COPILOT_TOOL_NAMES, *MCP_TOOL_NAMES):
        assert not _CONTENT_TOOL.search(name), name
    passed(f"GD-3 copilot {sorted(COPILOT_TOOL_NAMES)} / MCP {list(MCP_TOOL_NAMES)}")

    # -- criterion 3: the content and secrecy sweep --
    sweep = Sweep(values)
    sweep.add("event_hubs", "\n".join(str(v) for v in scan.mine))
    assert not scan.leaked_kinds, f"event hubs messages leak {sorted(scan.leaked_kinds)}"
    connection = env["NS_BLOB_CONNECTION_STRING"]
    sweep.add("archive", await container_text(connection, env["NS_ARCHIVE_CONTAINER"]))
    sweep.add("quarantine", await container_text(connection, env["NS_QUARANTINE_CONTAINER"]))
    hits = await audit_hits(auditor, domain)
    sweep.add("audit_search", json.dumps(hits, default=str))
    sweep.add("siem_formatter", siem_text(hits))
    for container in ("audit", "audit_tail"):
        sweep.add(
            f"cosmos_{container}",
            await cosmos_container_text(cosmos, cfg.store.database, container),
        )
    sweep.add("sink_payloads", sink_text(sink.directory))
    sweep.add("trail_response", json.dumps(trail))
    sweep.add("caplog", caplog.text)
    sweep.add("openapi_json", openapi_text())
    assert not sweep.leaks(), f"synthetic values found in: {sweep.leaks()}"
    passed("criterion 3: no raw synthetic value in any inspected source")
    print("NORTH STAR: " + "; ".join(steps))


async def _await_resolved(
    cfg: RuntimeConfig, caller: Caller, domain: str, violation_id: str
) -> Doc:
    """Run the evaluator again (a fresh role instance runs on its first tick) until the violation
    is ``resolved`` or the bounded wait ends."""
    path = f"/api/v1/governance/policy/domains/{_q(domain)}/violations/{violation_id}"
    roles = start_roles(cfg, ("policy_eval",))
    try:
        latest: Doc = {}

        async def resolved() -> Doc | None:
            nonlocal latest
            latest = _json(await caller.get(path), what="read the violation")["violation"]
            return latest if latest["status"] == "resolved" else None

        try:
            return await wait_for(resolved, "the violation to resolve", limit_s=75.0)
        except AssertionError:
            raise AssertionError(
                f"violation {violation_id} is still {latest.get('status')} after the suspension "
                "was applied and verified and the evaluator ran again: nothing resolves a "
                "violation when its fix executes (content_rule counts the findings of the last "
                "window_minutes regardless of the version's approval state)"
            ) from None
    finally:
        await roles.stop()
