"""PRP-132 item 7: rule -> incident -> a REAL local webhook receiver, once, signed.

Seeded violation -> ``AlertEvaluator`` (the ``alerting`` tick) -> incident + ``incident_opened`` in
the notification outbox -> ``NotificationDeliveryWorker`` -> stdlib HTTP server on loopback through
the real egress guard and webhook sender. A steward then acknowledges and resolves through the
``IncidentService`` (audited, ``incident_status_changed`` delivered), and a repeat of the signal
appends to the timeline instead of opening another incident. Not marked ``integration``: it needs
no emulator, so the CI python job runs it.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, cast

import pytest
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_contracts.policy.v1.policy_violation import PolicyViolationEvidence
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.actions.permissions import GrantTablePermissionRechecker
from neurosphere_core.admin.store import InMemoryAdminConfigRepository
from neurosphere_core.audit import AuditRepository, domain_audit_chain_id
from neurosphere_core.audit.store import InMemoryAuditStore
from neurosphere_core.governance.policy.ids import dedup_key
from neurosphere_core.governance.policy.memory_store import InMemoryViolationStore
from neurosphere_core.governance.policy.store import ViolationObservation
from neurosphere_core.incidents import build_rule, in_memory_incident_stores
from neurosphere_core.incidents.evaluator import AlertEvaluator
from neurosphere_core.incidents.service import IncidentService
from neurosphere_core.incidents.sources import ViolationSource
from neurosphere_core.notifications import (
    ChannelRegistry,
    InMemoryOutboxStore,
    NotificationPublisher,
    Outbox,
    SubscriptionResolver,
)
from neurosphere_core.notifications.egress import EgressGuard
from neurosphere_core.notifications.senders import verify_signature
from neurosphere_core.scope import IdentityScope
from neurosphere_workers.notifications.worker import NotificationDeliveryWorker
from opentelemetry.metrics import Meter
from pydantic import SecretStr

CUSTOMER = "acme"
CLOUD = "commercial"
DOMAIN = "commercial:acme:core:domain:team-a"
OTHER_DOMAIN = "commercial:acme:core:domain:team-b"
OWNER = "commercial:acme:entra:principal:p-" + "a" * 64
OTHER_OWNER = "commercial:acme:entra:principal:p-" + "b" * 64
AGENT = "commercial:acme:foundry:agent:triage-bot"
NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
HMAC_KEY = "hm" + "ac-key-" + "q4" * 8
HMAC_REF = "https://vault-a.vault.azure.net/secrets/hmac-key"
COMMENT = "Customer note naming Jane Example"


class Receiver:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                receiver.requests.append(
                    {
                        "path": self.path,
                        "headers": {k.lower(): v for k, v in self.headers.items()},
                        "body": self.rfile.read(length),
                    }
                )
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, format: str, *args: Any) -> None:
                return

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/hook"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> Receiver:
        self.thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


@pytest.fixture
def receiver() -> Iterator[Receiver]:
    with Receiver() as r:
        yield r


class Secrets:
    async def read(self, reference: CredentialReference) -> SecretStr:
        return SecretStr(HMAC_KEY)


class _Counter:
    def add(self, amount: int, attributes: dict[str, str] | None = None) -> None:
        return None


class _Meter:
    def create_counter(self, name: str, **_: Any) -> _Counter:
        return _Counter()


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def steward_scope() -> IdentityScope:
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": CLOUD,
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": f"commercial:{CUSTOMER}:entra:person:p-{'c' * 64}",
            "principal_pseudonym": f"p-{'c' * 64}",
            "principal_kind": "user",
        },
        "roles": [{"role": "domain_steward", "domain_ids": [DOMAIN]}],
        "allowed_domains": [DOMAIN],
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(b"steward").hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


async def _channel(
    admin: InMemoryAdminConfigRepository, name: str, domain: str, owner: str, url: str
) -> None:
    await admin.create(
        CUSTOMER,
        "notification_channel",
        f"hook-{name}",
        {
            "schema_version": "1.0.0",
            "channel_id": f"hook-{name}",
            "cloud": CLOUD,
            "customer_id": CUSTOMER,
            "domain_id": domain,
            "display_name": f"hook {name}",
            "kind": "webhook",
            "allowed_host": "localhost",
            "hmac_credential": {"kind": "key_vault_secret", "secret_uri": HMAC_REF},
            "local_sink": True,
            "local_sink_url": url,
            "enabled": True,
        },
        updated_by=owner,
    )
    await admin.create(
        CUSTOMER,
        "notification_subscription",
        f"sub-{name}",
        {
            "schema_version": "1.0.0",
            "subscription_id": f"sub-{name}",
            "cloud": CLOUD,
            "customer_id": CUSTOMER,
            "domain_id": domain,
            "channel_id": f"hook-{name}",
            "event_classes": ["incident_opened", "incident_status_changed"],
            "audience_roles": ["domain_steward"],
            "min_severity": "low",
            "enabled": True,
        },
        updated_by=owner,
    )


async def _violate(store: InMemoryViolationStore, at: datetime) -> None:
    observation = ViolationObservation(
        cloud=CLOUD,
        customer_id=CUSTOMER,
        domain_id=DOMAIN,
        policy_id="pii",
        policy_version=1,
        rule_id="r",
        rule_kind="data_sensitivity_access",
        severity="high",
        subject=TargetRef(canonical_id=AGENT, entity_type="agent"),
        evidence_class="reads_sensitive",
        evidence=(
            PolicyViolationEvidence.model_validate(
                {
                    "evidence_kind": "relation",
                    "ref": AGENT + "/reads",
                    "observed_at": "2026-11-20T09:00:00Z",
                }
            ),
        ),
        run_id="run-1",
        correlation_id="corr-test",
    )
    key = dedup_key("pii", "r", AGENT, "reads_sensitive")
    await store.upsert_observed(key, observation, now=at)


async def test_violation_to_signed_webhook_once_then_audited_lifecycle(
    receiver: Receiver,
) -> None:
    clock = Clock()
    admin = InMemoryAdminConfigRepository(cloud=CLOUD)
    grants = GrantTablePermissionRechecker()
    grants.grant(OWNER, CUSTOMER, DOMAIN, "data.read")
    grants.grant(OTHER_OWNER, CUSTOMER, OTHER_DOMAIN, "data.read")
    store = InMemoryOutboxStore()
    registry = ChannelRegistry(admin)
    resolver = SubscriptionResolver(registry, grants)
    outbox = Outbox(store, clock=clock)
    publisher = NotificationPublisher(resolver, outbox, registry)
    await admin.create(
        CUSTOMER,
        "system_setting",
        "notifications",
        {
            "schema_version": "1.0.0",
            "setting_key": "notifications",
            "enabled": True,
            "notifications": {
                "egress_allowed_hosts": ["localhost"],
                "max_attempts": 3,
                "retry_base_seconds": 30,
                "dedup_window_seconds": 900,
            },
        },
        updated_by=OWNER,
    )
    await _channel(admin, "a", DOMAIN, OWNER, receiver.url)
    # A subscription scoped to another domain must never hear about this incident.
    await _channel(admin, "b", OTHER_DOMAIN, OTHER_OWNER, receiver.url + "-other")

    stores = in_memory_incident_stores()
    audit = AuditRepository(InMemoryAuditStore(), clock=clock)
    await stores.rules.create(
        build_rule(
            {
                "display_name": "Violations",
                "domain_id": DOMAIN,
                "source": "policy_violation",
                "conditions": {
                    "min_severity": "medium",
                    "count_threshold": 1,
                    "window_minutes": 60,
                },
                "on_match": "notify_and_open_incident",
                "enabled": True,
                "severity": "high",
                "cooldown_minutes": 15,
            },
            alert_rule_id="violations",
            version=1,
            cloud=CLOUD,
            customer_id=CUSTOMER,
        )
    )
    violations = InMemoryViolationStore()
    await _violate(violations, clock.now)

    def evaluator() -> AlertEvaluator:
        return AlertEvaluator(
            stores,
            {"policy_violation": ViolationSource(violations)},
            publisher,
            customer_id=CUSTOMER,
            cloud=CLOUD,
            clock=clock,
        )

    delivery = NotificationDeliveryWorker(
        outbox=outbox,
        registry=registry,
        resolver=resolver,
        secrets=Secrets(),
        guard=EgressGuard(),
        audit=AuditRepository(InMemoryAuditStore(), clock=clock),
        customer_id=CUSTOMER,
        ns_env="local",
        deployment_cloud=CLOUD,
        clock=clock,
        meter=cast(Meter, _Meter()),
    )

    report = await evaluator().tick()
    assert report.opened == 1 and report.published == 1
    assert (await delivery.tick()).delivered == 1
    assert len(receiver.requests) == 1
    got = receiver.requests[0]
    assert got["path"] == "/hook"
    body = json.loads(got["body"])
    assert body["event_class"] == "incident_opened"
    assert body["domain_id"] == DOMAIN
    assert body["subject"]["entity_type"] == "incident"
    assert body["link"].startswith("/incidents/detail?")
    assert HMAC_KEY not in got["body"].decode("utf-8")
    assert AGENT + "/reads" not in got["body"].decode("utf-8")
    assert verify_signature(
        HMAC_KEY,
        got["headers"]["x-neurosphere-timestamp"],
        got["body"],
        got["headers"]["x-neurosphere-signature"],
    )

    # More passes and a restarted evaluator: no second incident, no second delivery.
    assert (await evaluator().tick()).opened == 0
    assert (await delivery.tick()).delivered == 0
    assert len(receiver.requests) == 1

    # The same subject signals again: appended, not opened.
    clock.now += timedelta(minutes=5)
    await _violate(violations, clock.now)
    repeat = await evaluator().tick()
    assert repeat.appended == 1 and repeat.opened == 0
    incidents = await stores.incidents.list_incidents(CUSTOMER, DOMAIN)
    assert len(incidents) == 1
    stored = incidents[0]
    assert stored.incident.signal_count == 2

    # A steward acknowledges, comments and resolves: audited, notified, comment kept out of audit.
    service = IncidentService(stores, audit, assignees=grants, publisher=publisher, clock=clock)
    scope = steward_scope()
    incident_id = stored.incident.incident_id.root
    acked = await service.move(
        scope, incident_id, "acknowledge", if_match=stored.etag, correlation_id="corr-ack"
    )
    commented = await service.comment(
        scope, incident_id, COMMENT, if_match=acked.etag, correlation_id="corr-note"
    )
    resolved = await service.move(
        scope, incident_id, "resolve", if_match=commented.etag, correlation_id="corr-resolve"
    )
    assert resolved.incident.status.root == "resolved"
    assert (await delivery.tick()).delivered == 2
    statuses = [json.loads(r["body"])["event_class"] for r in receiver.requests[1:]]
    assert statuses == ["incident_status_changed", "incident_status_changed"]
    assert all(r["path"] == "/hook" for r in receiver.requests)
    chain = domain_audit_chain_id(CUSTOMER, DOMAIN)
    records = list(await audit.read_range(chain, start=0, limit=100))
    operations = {r.operation for r in records}
    assert {"incident.acknowledge", "incident.comment", "incident.resolve"} <= operations
    assert COMMENT not in " ".join(r.model_dump_json() for r in records)
    timeline = await stores.incidents.timeline(CUSTOMER, DOMAIN, incident_id)
    kinds = [e.entry.entry_kind for e in timeline]
    assert kinds.count("signal_repeated") == 1 and kinds.count("status_changed") == 2
