"""``identity_entitlement`` evaluator (PRP-119 criterion 6): findings, approval, unused, truncation,
and discovery through PRP-105's registry."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from neurosphere_core.aggregates import AggregateWindow, aggregate_doc_id, format_bucket
from neurosphere_core.aggregates.subject import SubjectKind, SubjectLookup, SubjectPoint
from neurosphere_core.catalog.graph import RepositoryGraphQuery
from neurosphere_core.catalog.graph.access import AccessEngine
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.governance.policy.rule_plugins.identity_entitlement import (
    IdentityEntitlementEvaluator,
)
from neurosphere_core.governance.policy.rules import RuleBuildContext, RuleContext, RunBudget
from neurosphere_core.governance.policy.rules.registry import RuleEvaluatorRegistry

from .ie_support import (
    CLIENT_B,
    D1,
    D2,
    agent,
    agent_version,
    edge,
    grounding,
    identity,
    make_scope,
    policy,
    usage_edge,
)

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
COLLECTED: dict[str, Any] = {
    "entitlement_collection": "collected",
    "entitlement_collected_at": "2026-12-18T08:00:00Z",
    "entitlement_planes": "azure_rbac",
}
FULL = make_scope([D1, D2])
WRITE_PII = {
    "access": "write",
    "plane": "any",
    "sensitivity_categories": ["pii"],
    "allowed_when": "agent_version_approved",
}


class Metrics:
    def __init__(self, *series: str) -> None:
        self._series = set(series)

    async def latest_subject_points(
        self,
        customer_id: str,
        domain_id: str,
        kind: SubjectKind,
        keys: Sequence[str],
        window: AggregateWindow,
    ) -> SubjectLookup:
        start = format_bucket(window.start)
        points = {
            k: SubjectPoint(
                id=aggregate_doc_id(customer_id, domain_id, "subject", "hour", start, k),
                customer_id=customer_id,
                domain_id=domain_id,
                grain="hour",
                bucket_start=start,
                series_key=k,
                complete=True,
                subject_kind=kind,
                subject_key=k,
                event_count=4,
                missing_duration_count=0,
                unknown_outcome_count=0,
            )
            for k in keys
            if k in self._series
        }
        return SubjectLookup(points=points)

    async def newest_subject_points(
        self, customer_id: str, domain_id: str, window: AggregateWindow, limit: int
    ) -> SubjectLookup:
        return SubjectLookup(points={})


async def world(*, approved: bool = False, collected: bool = True) -> InMemoryCatalogRepository:
    repo = InMemoryCatalogRepository()
    av = agent_version("bot", state="approved" if approved else None)
    ident = identity(attributes=COLLECTED if collected else {})
    pii = grounding("pii", D1, sensitivity_categories=["pii"])
    for entity in (agent("bot"), av, ident, pii):
        await repo.create_entity(FULL, entity)
    await repo.put_edge(FULL, edge("runs_as", av.id, ident.id), None)
    await repo.put_edge(FULL, edge("entitled_to", ident.id, pii.id), None)
    return repo


def context(max_subjects: int = 1000) -> RuleContext:
    return RuleContext(
        scope=FULL,
        domain_ids=(D1,),
        now=NOW,
        budget=RunBudget.start(max_subjects, 60.0),
    )


def evaluator(repo: InMemoryCatalogRepository, metrics: Metrics | None = None) -> Any:
    return IdentityEntitlementEvaluator(repo, metrics or Metrics())


async def run(repo: InMemoryCatalogRepository, params: dict[str, Any], metrics: Metrics) -> Any:
    definition = policy(params)
    return await evaluator(repo, metrics).evaluate(context(), definition, definition.rules[0])


async def test_unapproved_version_that_could_write_pii_is_a_finding_with_evidence() -> None:
    outcome = await run(await world(), WRITE_PII, Metrics())
    assert len(outcome.findings) == 1
    finding = outcome.findings[0]
    assert finding.subject_type == "agent_version"
    assert finding.evidence_class == "identity_entitlement"
    assert {e.kind for e in finding.evidence} == {"relation", "catalog_entity"}
    assert finding.categories == ("pii",)
    assert len(finding.evidence) == 4


async def test_approved_version_is_allowed_but_exception_only_still_flags() -> None:
    repo = await world(approved=True)
    assert (await run(repo, WRITE_PII, Metrics())).findings == ()
    flagged = await run(repo, {**WRITE_PII, "allowed_when": "exception_only"}, Metrics())
    assert len(flagged.findings) == 1


async def test_access_floor_and_category_filter() -> None:
    repo = await world()
    assert (
        await run(repo, {**WRITE_PII, "sensitivity_categories": ["phi"]}, Metrics())
    ).findings == ()
    admin = await run(repo, {**WRITE_PII, "access": "admin"}, Metrics())
    assert len(admin.findings) == 1  # the example holds an admin entitlement


async def test_unused_for_days_needs_known_non_use_and_activity_evidence() -> None:
    repo = await world()
    params = {**WRITE_PII, "unused_for_days": 30}
    active = Metrics("agent:commercial:acme:foundry:agent:bot")
    assert len((await run(repo, params, active)).findings) == 1
    assert (await run(repo, params, Metrics())).findings == ()  # no activity evidence
    await repo.put_edge(
        FULL,
        usage_edge("writes", "bot", grounding("pii", D1).id, "2026-12-15T00:00:00Z"),
        None,
    )
    assert (await run(repo, params, active)).findings == ()  # used in the window


async def test_uncollected_identity_makes_the_outcome_truncated_not_clean() -> None:
    outcome = await run(await world(collected=False), WRITE_PII, Metrics())
    assert outcome.findings == ()
    assert outcome.truncated
    assert outcome.reason == "source_truncated"


async def test_subject_budget_truncates() -> None:
    repo = await world()
    definition = policy({**WRITE_PII, "access": "read"})
    outcome = await evaluator(repo).evaluate(context(1), definition, definition.rules[0])
    assert outcome.truncated


async def test_out_of_scope_identity_is_not_a_reason_to_truncate() -> None:
    repo = await world()
    other = identity(client_id=CLIENT_B, domain=D2, attributes={})
    await repo.create_entity(FULL, other)
    wide = RuleContext(scope=FULL, domain_ids=(D1, D2), now=NOW, budget=RunBudget.start(1000, 60.0))
    definition = policy(WRITE_PII)
    outcome = await evaluator(repo).evaluate(wide, definition, definition.rules[0])
    definition = policy(WRITE_PII)
    narrow = RuleContext(
        scope=make_scope([D1]),
        domain_ids=(D1,),
        now=NOW,
        budget=RunBudget.start(1000, 60.0),
    )
    scoped = await evaluator(repo).evaluate(narrow, definition, definition.rules[0])
    assert not scoped.truncated
    assert len(scoped.findings) == 1
    assert outcome.truncated  # the wide scope does see the uncollected identity


def test_registry_discovers_identity_entitlement() -> None:
    repo = InMemoryCatalogRepository()
    graph = RepositoryGraphQuery(repo, None, now=lambda: NOW)  # type: ignore[arg-type]
    ctx = RuleBuildContext(
        catalog=repo,
        metrics=Metrics(),
        access=AccessEngine(repo, graph),
        cosmos_client=None,
        cloud="commercial",
        scope_provider=None,  # type: ignore[arg-type]
        clock=lambda: NOW,
    )
    registry = RuleEvaluatorRegistry()
    registry.discover(ctx)
    assert registry.status("identity_entitlement") == "available"
    assert "identity_entitlement" in registry.available_kinds
