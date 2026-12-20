"""PRP-132 item 3: rule -> incident -> one notification; restart, race and no-rule safety."""

from __future__ import annotations

import ast
import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.policy.v1.policy_violation import PolicyViolationEvidence
from neurosphere_core.actions.permissions import GrantTablePermissionRechecker
from neurosphere_core.admin.store import InMemoryAdminConfigRepository
from neurosphere_core.governance.policy.ids import dedup_key
from neurosphere_core.governance.policy.memory_store import InMemoryViolationStore
from neurosphere_core.governance.policy.store import ViolationObservation
from neurosphere_core.incidents import build_rule, in_memory_incident_stores
from neurosphere_core.incidents.evaluator import AlertEvaluator
from neurosphere_core.incidents.sources import ViolationSource
from neurosphere_core.notifications import (
    ChannelRegistry,
    InMemoryOutboxStore,
    NotificationPublisher,
    Outbox,
    SubscriptionResolver,
)

import neurosphere_workers.alerting as package
from neurosphere_workers.alerting import AlertingWorker

CUSTOMER = "acme"
DOMAIN_A = "commercial:acme:core:domain:team-a"
DOMAIN_B = "commercial:acme:core:domain:team-b"
AGENT_A = "commercial:acme:foundry:agent:triage-bot"
AGENT_B = "commercial:acme:foundry:agent:payroll-bot"
OWNER_A = "commercial:acme:entra:principal:p-" + "a" * 64
OWNER_B = "commercial:acme:entra:principal:p-" + "b" * 64
NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class FlakyPublisher:
    """Fails the first ``failures`` publishes (a crash between opening and notifying)."""

    def __init__(self, inner: NotificationPublisher, failures: int) -> None:
        self.inner = inner
        self.failures = failures

    async def publish(self, event: Any) -> Any:
        if self.failures > 0:
            self.failures -= 1
            raise RuntimeError("outbox down")
        return await self.inner.publish(event)


class Rig:
    def __init__(self) -> None:
        self.admin = InMemoryAdminConfigRepository(cloud="commercial")
        self.grants = GrantTablePermissionRechecker()
        self.outbox_store = InMemoryOutboxStore()
        registry = ChannelRegistry(self.admin)
        self.clock = Clock()
        self.publisher = NotificationPublisher(
            SubscriptionResolver(registry, self.grants),
            Outbox(self.outbox_store, clock=self.clock),
            registry,
        )
        self.stores = in_memory_incident_stores()
        self.violations = InMemoryViolationStore()

    async def subscribe(self, name: str, domain: str, owner: str) -> None:
        await self.admin.create(
            CUSTOMER,
            "notification_channel",
            f"chan-{name}",
            {
                "schema_version": "1.0.0",
                "channel_id": f"chan-{name}",
                "cloud": "commercial",
                "customer_id": CUSTOMER,
                "domain_id": domain,
                "display_name": name,
                "kind": "webhook",
                "allowed_host": "localhost",
                "local_sink": True,
                "local_sink_url": "http://127.0.0.1:9000/hook",
                "enabled": True,
            },
            updated_by=owner,
        )
        await self.admin.create(
            CUSTOMER,
            "notification_subscription",
            f"sub-{name}",
            {
                "schema_version": "1.0.0",
                "subscription_id": f"sub-{name}",
                "cloud": "commercial",
                "customer_id": CUSTOMER,
                "domain_id": domain,
                "channel_id": f"chan-{name}",
                "event_classes": ["incident_opened", "incident_status_changed"],
                "audience_roles": ["domain_steward"],
                "min_severity": "low",
                "enabled": True,
            },
            updated_by=owner,
        )
        self.grants.grant(owner, CUSTOMER, domain, "data.read")

    async def rule(self, rule_id: str = "violations", domain: str = DOMAIN_A, **extra: Any) -> None:
        body: dict[str, Any] = {
            "display_name": "Violations",
            "domain_id": domain,
            "source": "policy_violation",
            "conditions": {"min_severity": "medium", "count_threshold": 1, "window_minutes": 60},
            "on_match": "notify_and_open_incident",
            "enabled": True,
            "severity": "high",
            "cooldown_minutes": 15,
            **extra,
        }
        rule = build_rule(
            body, alert_rule_id=rule_id, version=1, cloud="commercial", customer_id=CUSTOMER
        )
        await self.stores.rules.create(rule)

    async def violate(self, subject: str, domain: str = DOMAIN_A) -> None:
        observation = ViolationObservation(
            cloud="commercial",
            customer_id=CUSTOMER,
            domain_id=domain,
            policy_id="pii",
            policy_version=1,
            rule_id="r",
            rule_kind="data_sensitivity_access",
            severity="high",
            subject=TargetRef(canonical_id=subject, entity_type="agent"),
            evidence_class="reads_sensitive",
            evidence=(
                PolicyViolationEvidence.model_validate(
                    {
                        "evidence_kind": "relation",
                        "ref": subject + "/reads",
                        "observed_at": "2026-11-20T09:00:00Z",
                    }
                ),
            ),
            run_id="run-1",
            correlation_id="corr-test",
        )
        key = dedup_key("pii", "r", subject, "reads_sensitive")
        await self.violations.upsert_observed(key, observation, now=self.clock.now)

    def evaluator(self, publisher: Any = None) -> AlertEvaluator:
        return AlertEvaluator(
            self.stores,
            {"policy_violation": ViolationSource(self.violations)},
            publisher or self.publisher,
            customer_id=CUSTOMER,
            cloud="commercial",
            clock=self.clock,
        )

    async def rows(self) -> list[Any]:
        return list(await self.outbox_store.list_deliveries(CUSTOMER))

    async def incidents(self, domain: str = DOMAIN_A) -> list[Any]:
        return await self.stores.incidents.list_incidents(CUSTOMER, domain)


async def _rig() -> Rig:
    rig = Rig()
    await rig.subscribe("a", DOMAIN_A, OWNER_A)
    await rig.subscribe("b", DOMAIN_B, OWNER_B)
    return rig


async def test_a_matching_violation_opens_one_incident_and_one_notification() -> None:
    rig = await _rig()
    await rig.rule()
    await rig.violate(AGENT_A)
    report = await AlertingWorker(rig.evaluator()).tick()
    assert report is not None and report.opened == 1 and report.published == 1
    incidents = await rig.incidents()
    assert len(incidents) == 1
    incident = incidents[0].incident
    assert incident.alert_rule_id.root == "violations"
    assert incident.subject_id.root == AGENT_A
    assert incident.links[0].link_kind == "policy_violation"
    rows = await rig.rows()
    assert [r.delivery.event_class.root for r in rows] == ["incident_opened"]
    assert {r.delivery.subscription_id.root for r in rows} == {"sub-a"}
    # A second pass over the same violation changes nothing and notifies nobody again.
    again = await rig.evaluator().tick()
    assert again.opened == 0 and again.appended == 0
    assert len(await rig.rows()) == 1


async def test_a_repeat_appends_and_the_incident_domain_is_the_subject_domain() -> None:
    rig = await _rig()
    await rig.rule()
    await rig.violate(AGENT_A)
    await rig.evaluator().tick()
    rig.clock.now += timedelta(minutes=5)
    await rig.violate(AGENT_A)  # re-observed: occurrence 2
    report = await rig.evaluator().tick()
    assert report.appended == 1 and report.opened == 0
    incidents = await rig.incidents()
    assert len(incidents) == 1 and incidents[0].incident.signal_count == 2
    # A violation in another domain never reaches this rule's incidents.
    await rig.violate(AGENT_B, domain=DOMAIN_B)
    await rig.evaluator().tick()
    assert await rig.incidents(DOMAIN_B) == []


async def test_a_crash_between_opening_and_notifying_delivers_once() -> None:
    rig = await _rig()
    await rig.rule()
    await rig.violate(AGENT_A)
    flaky = FlakyPublisher(rig.publisher, failures=1)
    first = await rig.evaluator(flaky).tick()
    assert first.opened == 1 and await rig.rows() == []
    stored = (await rig.incidents())[0]
    assert stored.opened_notified is False
    # The restarted worker re-publishes the same dedup key ...
    second = await rig.evaluator().tick()
    assert second.published == 1
    # ... and later passes publish nothing again.
    await rig.evaluator().tick()
    rows = await rig.rows()
    assert len(rows) == 1 and rows[0].delivery.event_class.root == "incident_opened"


async def test_two_workers_racing_open_one_incident_and_notify_once() -> None:
    rig = await _rig()
    await rig.rule()
    await rig.violate(AGENT_A)
    await asyncio.gather(*(rig.evaluator().tick() for _ in range(4)))
    assert len(await rig.incidents()) == 1
    assert len(await rig.rows()) == 1


async def test_no_rules_changes_nothing_and_a_malformed_rule_is_skipped() -> None:
    rig = await _rig()
    await rig.violate(AGENT_A)
    report = await rig.evaluator().tick()
    assert report.rules == 0 and await rig.incidents() == [] and await rig.rows() == []
    await rig.stores.rules.documents.create(
        {
            "id": "broken",
            "doc_type": "alert_rule",
            "customer_id": CUSTOMER,
            "domain_id": DOMAIN_A,
            "alert_rule_id": "broken",
            "source": 42,
        }
    )
    await rig.rule()
    report = await rig.evaluator().tick()
    assert "alert_rule_malformed" in report.reasons
    assert report.opened == 1


async def test_disabled_rules_and_cleared_signals_never_resolve() -> None:
    rig = await _rig()
    await rig.rule()
    await rig.rule("off", enabled=False)
    await rig.violate(AGENT_A)
    report = await rig.evaluator().tick()
    assert "alert_rule_disabled" in report.reasons
    # The violation ages out of the window: signal_cleared, still open.
    rig.clock.now += timedelta(hours=2)
    cleared = await rig.evaluator().tick()
    assert cleared.cleared == 1
    incident = (await rig.incidents())[0].incident
    assert incident.status.root == "open"


def test_the_worker_package_never_imports_the_action_service() -> None:
    root = Path(package.__file__).parent
    offenders: list[str] = []
    for path in root.rglob("*.py"):
        if "tests" in path.relative_to(root).parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names: list[str] = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            offenders += [f"{path.name}:{n}" for n in names if "neurosphere_core.actions" in n]
    assert offenders == []
