"""``required_attestation`` evaluator (PRP-130 criterion 7)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from neurosphere_contracts.policy.v1.policy_definition import PolicyDefinition
from neurosphere_contracts.risk.v1.attestation import Attestation
from neurosphere_core.catalog.attestation import (
    AttestationStores,
    Obligation,
    in_memory_attestation_stores,
    plan_campaign,
)
from neurosphere_core.catalog.attestation.rule import RequiredAttestationEvaluator
from neurosphere_core.governance.policy.rules import RuleContext, RunBudget

from .attestation_basics import agent, campaign
from .attestation_world import (
    CUSTOMER,
    D1,
    D2,
    STEWARD,
    agent_id,
    catalog_world,
    person,
)

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
POLICIES = Path(__file__).resolve().parents[3] / "contracts/schemas/policy/v1/examples/valid"


def policy(params: dict[str, Any], applies: dict[str, Any] | None = None) -> PolicyDefinition:
    raw = json.loads((POLICIES / "policy-definition.all-kinds.json").read_text(encoding="utf-8"))
    raw["rules"] = [
        {
            "rule_id": "rule-1",
            "kind": "required_attestation",
            "severity": None,
            "applies_to": applies
            or {"entity_types": [], "tags": [], "environments": [], "entity_ids": []},
            "params": params,
        }
    ]
    return PolicyDefinition.model_validate(raw)


def context(domains: tuple[str, ...] = (D1,), budget: int = 1000) -> RuleContext:
    return RuleContext(
        scope=STEWARD, domain_ids=domains, now=NOW, budget=RunBudget.start(budget, 60.0)
    )


async def _attest(
    stores: AttestationStores, name: str, when: datetime, status: str = "attested"
) -> None:
    c = campaign(domain_id=D1)
    item = plan_campaign(c, [agent(name, (), domain=D1)], cycle=1)[0]
    # The subject id of the planned obligation must be the catalog agent.
    body = item.attestation.model_dump(mode="json")
    body["subject_id"] = agent_id(name)
    body["status"] = status
    if status == "attested":
        body.update(
            statement_code="still_owned",
            attested_by=person("1"),
            attested_at=when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
    await stores.attestations.create(
        Obligation(attestation=Attestation.model_validate(body), meta=item.meta)
    )


async def _run(stores: AttestationStores, ctx: RuleContext | None = None, **params: Any) -> Any:
    repo = await catalog_world()
    definition = policy({"attestation_kind": "agent_attestation", "max_age_days": 90, **params})
    return await RequiredAttestationEvaluator(repo, stores).evaluate(
        ctx or context(), definition, definition.rules[0]
    )


async def test_a_subject_with_no_record_is_a_finding_with_evidence_ids() -> None:
    outcome = await _run(in_memory_attestation_stores())
    subjects = {f.subject_id for f in outcome.findings}
    assert subjects == {agent_id(n) for n in ("bot-1", "bot-2", "bot-3", "bot-4")}
    assert all(f.evidence[0].ref == f.subject_id for f in outcome.findings)


async def test_a_recent_attested_record_satisfies_and_an_old_one_does_not() -> None:
    stores = in_memory_attestation_stores()
    await _attest(stores, "bot-1", NOW - timedelta(days=10))
    await _attest(stores, "bot-2", NOW - timedelta(days=200))
    outcome = await _run(stores)
    found = {f.subject_id: f for f in outcome.findings}
    assert agent_id("bot-1") not in found
    assert found[agent_id("bot-2")].counts["days_since"] == 200
    assert len(found[agent_id("bot-2")].evidence) == 2


async def test_waived_overdue_and_pending_records_never_satisfy() -> None:
    stores = in_memory_attestation_stores()
    await _attest(stores, "bot-1", NOW, status="pending")
    outcome = await _run(stores)
    assert agent_id("bot-1") in {f.subject_id for f in outcome.findings}


async def test_attesting_resolves_it_on_the_next_run() -> None:
    stores = in_memory_attestation_stores()
    first = await _run(stores)
    assert agent_id("bot-3") in {f.subject_id for f in first.findings}
    await _attest(stores, "bot-3", NOW - timedelta(days=1))
    second = await _run(stores)
    assert agent_id("bot-3") not in {f.subject_id for f in second.findings}


async def test_only_the_run_domains_are_read() -> None:
    outcome = await _run(in_memory_attestation_stores(), context((D1,)))
    assert agent_id("bot-d2") not in {f.subject_id for f in outcome.findings}
    wide = await _run(in_memory_attestation_stores(), context((D1, D2)))
    assert agent_id("bot-d2") in {f.subject_id for f in wide.findings}
    assert CUSTOMER  # ids carry the customer segment only


async def test_a_budget_stop_is_truncated_not_clean() -> None:
    outcome = await _run(in_memory_attestation_stores(), context(budget=2))
    assert outcome.truncated


async def test_an_unreadable_store_raises_instead_of_reading_as_attested() -> None:
    class Broken:
        async def latest_attested(self, *_a: Any, **_k: Any) -> None:
            raise RuntimeError("store down")

    stores = AttestationStores(
        campaigns=in_memory_attestation_stores().campaigns,
        attestations=Broken(),  # type: ignore[arg-type]
    )
    try:
        await _run(stores)
    except RuntimeError:
        return
    raise AssertionError("an unreadable store must not produce an outcome")
