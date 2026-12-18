"""PRP-115 item 7: a budget crossing reaches a REAL local webhook receiver, once, signed.

Ledger -> ``BudgetEvalWorker`` -> notification outbox -> ``NotificationDeliveryWorker`` -> stdlib
HTTP server on loopback through the real egress guard and webhook sender. Not marked
``integration``: it needs no emulator. Repeated ticks and a restarted worker send nothing more, and
the body carries neither the signing key nor a ledger line item.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, cast

import pytest
from neurosphere_contracts.admin.v1.budget import SpendBudget
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.actions.permissions import GrantTablePermissionRechecker
from neurosphere_core.admin.store import InMemoryAdminConfigRepository
from neurosphere_core.audit import AuditRepository
from neurosphere_core.audit.store import InMemoryAuditStore
from neurosphere_core.ledger import CostLedger, InMemoryLedgerStore, Observation
from neurosphere_core.ledger.service import StoreLedgerReader
from neurosphere_core.notifications import (
    ChannelRegistry,
    InMemoryOutboxStore,
    NotificationPublisher,
    Outbox,
    SubscriptionResolver,
)
from neurosphere_core.notifications.egress import EgressGuard
from neurosphere_core.notifications.senders import verify_signature
from neurosphere_workers.budget_eval.worker import BudgetEvalWorker
from neurosphere_workers.notifications.worker import NotificationDeliveryWorker
from opentelemetry.metrics import Meter
from pydantic import SecretStr

CUSTOMER = "acme"
CLOUD = "commercial"
DOMAIN = "commercial:acme:core:domain:team-a"
OWNER = "commercial:acme:entra:principal:p-" + "a" * 64
NOW = datetime(2026, 10, 20, 12, tzinfo=UTC)
HMAC_KEY = "hm" + "ac-key-" + "q4" * 8
HMAC_REF = "https://vault-a.vault.azure.net/secrets/hmac-key"
LINE_ITEM_DOC = "d" * 64


class Receiver:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                receiver.requests.append(
                    {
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


async def _rig(url: str) -> tuple[BudgetEvalWorker, NotificationDeliveryWorker, Any]:
    admin = InMemoryAdminConfigRepository(cloud=CLOUD)
    grants = GrantTablePermissionRechecker()
    grants.grant(OWNER, CUSTOMER, DOMAIN, "data.read")
    store = InMemoryOutboxStore()
    registry = ChannelRegistry(admin)
    resolver = SubscriptionResolver(registry, grants)
    outbox = Outbox(store, clock=lambda: NOW)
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
    await admin.create(
        CUSTOMER,
        "notification_channel",
        "hook-a",
        {
            "schema_version": "1.0.0",
            "channel_id": "hook-a",
            "cloud": CLOUD,
            "customer_id": CUSTOMER,
            "domain_id": DOMAIN,
            "display_name": "hook a",
            "kind": "webhook",
            "allowed_host": "localhost",
            "hmac_credential": {"kind": "key_vault_secret", "secret_uri": HMAC_REF},
            "local_sink": True,
            "local_sink_url": url,
            "enabled": True,
        },
        updated_by=OWNER,
    )
    await admin.create(
        CUSTOMER,
        "notification_subscription",
        "sub-a",
        {
            "schema_version": "1.0.0",
            "subscription_id": "sub-a",
            "cloud": CLOUD,
            "customer_id": CUSTOMER,
            "domain_id": DOMAIN,
            "channel_id": "hook-a",
            "event_classes": ["budget_threshold_crossed"],
            "audience_roles": ["domain_steward"],
            "min_severity": "low",
            "enabled": True,
        },
        updated_by=OWNER,
    )
    ledger_store = InMemoryLedgerStore()
    await CostLedger(ledger_store).record(
        CUSTOMER,
        "r1",
        "tokens",
        Observation(
            observation_kind="billing",
            doc_id=LINE_ITEM_DOC,
            kind="invoiced",
            amount=Decimal("820.00"),
            currency="USD",
            price_unresolved=False,
            observed_at=datetime(2026, 10, 5, tzinfo=UTC),
            cloud=CLOUD,
            source_id="src-1",
            domain_id=DOMAIN,
        ),
    )
    budget = SpendBudget.model_validate(
        {
            "schema_version": "1.0.0",
            "budget_id": "bud-1",
            "domain_id": DOMAIN,
            "period": "monthly",
            "amount": "1000",
            "currency": "USD",
            "thresholds_percent": [50, 80, 100],
        }
    )

    async def source() -> list[Any]:
        return [budget]

    def make_budget_worker() -> BudgetEvalWorker:
        return BudgetEvalWorker(
            source,
            StoreLedgerReader(ledger_store),
            publisher,
            customer_id=CUSTOMER,
            cloud=CLOUD,
            clock=lambda: NOW,
        )

    delivery = NotificationDeliveryWorker(
        outbox=outbox,
        registry=registry,
        resolver=resolver,
        secrets=Secrets(),
        guard=EgressGuard(),
        audit=AuditRepository(InMemoryAuditStore(), clock=lambda: NOW),
        customer_id=CUSTOMER,
        ns_env="local",
        deployment_cloud=CLOUD,
        clock=lambda: NOW,
        meter=cast(Meter, _Meter()),
    )
    return make_budget_worker(), delivery, make_budget_worker


async def test_crossing_is_delivered_once_signed_and_never_repeated(receiver: Receiver) -> None:
    budget_worker, delivery, make_again = await _rig(receiver.url)
    first = await budget_worker.tick()
    assert first.published >= 2
    report = await delivery.tick()
    assert report.delivered == 2
    assert len(receiver.requests) == 2
    classes = set()
    for got in receiver.requests:
        doc = json.loads(got["body"])
        classes.add(doc["event_class"])
        assert doc["domain_id"] == DOMAIN
        assert doc["link"].startswith("/admin/pricing?")
        assert LINE_ITEM_DOC not in got["body"].decode("utf-8")
        assert HMAC_KEY not in got["body"].decode("utf-8")
        assert verify_signature(
            HMAC_KEY,
            got["headers"]["x-neurosphere-timestamp"],
            got["body"],
            got["headers"]["x-neurosphere-signature"],
        )
    assert classes == {"budget_threshold_crossed"}
    thresholds = sorted(
        "threshold=50" if "threshold=50" in json.loads(r["body"])["link"] else "threshold=80"
        for r in receiver.requests
    )
    assert thresholds == ["threshold=50", "threshold=80"]

    # More ticks, and a restarted evaluator over the same outbox: no new delivery.
    assert (await budget_worker.tick()).published == 0
    assert (await make_again().tick()).published == 0
    assert (await delivery.tick()).delivered == 0
    assert len(receiver.requests) == 2
