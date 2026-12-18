"""PRP-115 item 2: one event per (budget, period, threshold), scope rule, no action imports."""

from __future__ import annotations

import ast
import logging
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from neurosphere_contracts.admin.v1.budget import SpendBudget
from neurosphere_core.actions.permissions import GrantTablePermissionRechecker
from neurosphere_core.admin.store import InMemoryAdminConfigRepository
from neurosphere_core.ledger import CostLedger, InMemoryLedgerStore, Observation
from neurosphere_core.ledger.service import StoreLedgerReader
from neurosphere_core.notifications import (
    ChannelRegistry,
    InMemoryOutboxStore,
    NotificationPublisher,
    Outbox,
    SubscriptionResolver,
)

import neurosphere_workers.budget_eval as package
from neurosphere_workers.budget_eval.worker import (
    BUDGET_INVALID,
    BUDGET_STORE_UNAVAILABLE,
    PUBLISH_FAILED,
    BudgetEvalWorker,
)

CUSTOMER = "acme"
DOMAIN_A = "commercial:acme:core:domain:team-a"
DOMAIN_B = "commercial:acme:core:domain:team-b"
OWNER_A = "commercial:acme:entra:principal:p-" + "a" * 64
OWNER_B = "commercial:acme:entra:principal:p-" + "b" * 64
NOW = datetime(2026, 10, 20, 12, tzinfo=UTC)
CLASSES = [
    "budget_threshold_crossed",
    "budget_projection_exceeds_limit",
    "budget_not_evaluable",
]


def _budget(**overrides: Any) -> SpendBudget:
    body: dict[str, Any] = {
        "schema_version": "1.0.0",
        "budget_id": "bud-1",
        "domain_id": DOMAIN_A,
        "period": "monthly",
        "amount": "1000",
        "currency": "USD",
        "thresholds_percent": [50, 80, 100],
    }
    body.update(overrides)
    return SpendBudget.model_validate(body)


def _obs(doc: str, amount: str | None, domain: str) -> Observation:
    return Observation(
        observation_kind="billing",
        doc_id=doc * 64,
        kind="invoiced" if amount else "estimated",
        amount=Decimal(amount) if amount else None,
        currency="USD" if amount else None,
        price_unresolved=amount is None,
        observed_at=datetime(2026, 10, 5, tzinfo=UTC),
        cloud="commercial",
        source_id="src-1",
        domain_id=domain,
    )


class Rig:
    def __init__(self) -> None:
        self.admin = InMemoryAdminConfigRepository(cloud="commercial")
        self.grants = GrantTablePermissionRechecker()
        self.outbox_store = InMemoryOutboxStore()
        registry = ChannelRegistry(self.admin)
        self.publisher = NotificationPublisher(
            SubscriptionResolver(registry, self.grants),
            Outbox(self.outbox_store, clock=lambda: NOW),
            registry,
        )
        self.ledger_store = InMemoryLedgerStore()
        self.ledger = CostLedger(self.ledger_store)
        self.budgets: list[Any] = [_budget()]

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
                "event_classes": CLASSES,
                "audience_roles": ["domain_steward"],
                "min_severity": "low",
                "enabled": True,
            },
            updated_by=owner,
        )
        self.grants.grant(owner, CUSTOMER, domain, "data.read")

    async def rows(self) -> list[Any]:
        return list(await self.outbox_store.list_deliveries(CUSTOMER))

    def worker(self, publisher: Any = None) -> BudgetEvalWorker:
        async def source() -> list[Any]:
            return list(self.budgets)

        return BudgetEvalWorker(
            source,
            StoreLedgerReader(self.ledger_store),
            publisher or self.publisher,
            customer_id=CUSTOMER,
            cloud="commercial",
            clock=lambda: NOW,
        )


async def _rig() -> Rig:
    rig = Rig()
    await rig.subscribe("a", DOMAIN_A, OWNER_A)
    await rig.subscribe("b", DOMAIN_B, OWNER_B)
    await rig.ledger.record(CUSTOMER, "r1", "tokens", _obs("a", "820.00", DOMAIN_A))
    await rig.ledger.record(CUSTOMER, "r2", "tokens", _obs("b", "5000.00", DOMAIN_B))
    return rig


async def test_820_of_1000_publishes_50_and_80_once_even_after_two_ticks() -> None:
    rig = await _rig()
    worker = rig.worker()
    first = await worker.tick()
    second = await worker.tick()
    rows = await rig.rows()
    crossings = [r for r in rows if r.delivery.event_class.root == "budget_threshold_crossed"]
    assert len(crossings) == 2
    assert first.published >= 2 and second.published == 0
    assert len({r.delivery.dedup_key for r in crossings}) == 2
    # A fresh worker over the same outbox (a restart) publishes nothing new either.
    again = await rig.worker().tick()
    assert again.published == 0
    assert len(await rig.rows()) == len(rows)


async def test_only_subscriptions_covering_the_budget_domain_receive_it() -> None:
    rig = await _rig()
    await rig.worker().tick()
    rows = await rig.rows()
    assert rows
    assert {r.delivery.domain_id.root for r in rows} == {DOMAIN_A}
    assert {r.delivery.subscription_id.root for r in rows} == {"sub-a"}


async def test_message_has_ids_percent_and_link_but_no_secret_or_ledger_line() -> None:
    rig = await _rig()
    await rig.worker().tick()
    for row in await rig.rows():
        text = row.delivery.model_dump_json()
        assert "bud-1" in text
        assert "/admin/pricing?" in text
        assert "src-1" not in text and "820.00" not in row.delivery.link


async def test_unresolved_entries_publish_a_lower_bound_crossing() -> None:
    rig = await _rig()
    await rig.ledger.record(CUSTOMER, "r3", "tokens", _obs("c", None, DOMAIN_A))
    await rig.worker().tick()
    titles = [r.delivery.title for r in await rig.rows()]
    assert titles
    assert all("at least" in t for t in titles if "reached" in t)
    links = [r.delivery.link for r in await rig.rows() if "reached" in r.delivery.title]
    assert all("lower_bound=true" in link for link in links)


async def test_not_evaluable_budget_publishes_one_not_evaluable_event_and_no_crossing() -> None:
    rig = await _rig()
    rig.budgets = [_budget(tags_filter={"team": "x"})]
    await rig.worker().tick()
    await rig.worker().tick()
    rows = await rig.rows()
    assert {r.delivery.event_class.root for r in rows} == {"budget_not_evaluable"}
    assert len(rows) == 1


async def test_rolled_over_period_announces_again() -> None:
    rig = await _rig()
    await rig.worker().tick()
    before = len(await rig.rows())
    await rig.ledger.record(
        CUSTOMER,
        "nov",
        "tokens",
        Observation(
            observation_kind="billing",
            doc_id="d" * 64,
            kind="invoiced",
            amount=Decimal("900.00"),
            currency="USD",
            observed_at=datetime(2026, 11, 3, tzinfo=UTC),
            cloud="commercial",
            source_id="src-1",
            domain_id=DOMAIN_A,
        ),
    )
    november = BudgetEvalWorker(
        _source(rig),
        StoreLedgerReader(rig.ledger_store),
        rig.publisher,
        customer_id=CUSTOMER,
        cloud="commercial",
        clock=lambda: datetime(2026, 11, 20, tzinfo=UTC),
    )
    await november.tick()
    assert len(await rig.rows()) > before


def _source(rig: Rig) -> Any:
    async def source() -> list[Any]:
        return list(rig.budgets)

    return source


async def test_malformed_stored_budget_is_skipped_and_never_throws(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = await _rig()
    rig.budgets = [{"not": "a budget"}, None, _budget()]
    with caplog.at_level(logging.WARNING):
        report = await rig.worker().tick()
    assert report.skipped == 2
    assert report.reasons.count(BUDGET_INVALID) == 2
    assert report.budgets == 1
    assert report.published >= 2
    assert "not" not in caplog.text.replace("budget", "")


async def test_store_failure_is_a_defined_logged_reason_not_an_exception(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = await _rig()

    async def broken() -> list[Any]:
        raise RuntimeError("cosmos down")

    worker = BudgetEvalWorker(
        broken,
        StoreLedgerReader(rig.ledger_store),
        rig.publisher,
        customer_id=CUSTOMER,
        cloud="commercial",
        clock=lambda: NOW,
    )
    with caplog.at_level(logging.WARNING):
        report = await worker.tick()
    assert report.reasons == [BUDGET_STORE_UNAVAILABLE]
    assert "budget_eval.store_unavailable" in {getattr(r, "event", "") for r in caplog.records}


async def test_failing_publisher_is_logged_and_retried_next_tick() -> None:
    rig = await _rig()

    class Flaky:
        calls = 0

        async def publish(self, event: Any) -> Any:
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise RuntimeError("outbox down")
            return await rig.publisher.publish(event)

    worker = rig.worker(Flaky())
    first = await worker.tick()
    assert PUBLISH_FAILED in first.reasons
    second = await worker.tick()
    assert second.published >= 1
    assert len([r for r in await rig.rows() if "reached 50%" in r.delivery.title]) == 1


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
            if isinstance(node, ast.Attribute) and node.attr in {"draft", "confirm", "apply"}:
                offenders.append(f"{path.name}:.{node.attr}")
    assert offenders == []
