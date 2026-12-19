"""Plugin for the ``identity_entitlement`` rule kind (PRP-119 item 3): ``build(ctx)``.

The rule says an agent whose run-as identity holds an entitlement of a given access and plane
over data of the listed sensitivity categories must be an approved agent version
(``allowed_when: agent_version_approved``) or hold an exception (``exception_only``: every such
subject is in violation and an approved exception resolves it). With ``unused_for_days`` only an
entitlement the subject has not used inside that window violates, and only where the subject has
activity evidence.

One ``CouldAccessEngine.who_could`` walk per evaluation (the same walk the route uses, no copy),
lowered to what is left of the rule's budget. Evidence per subject: the ``entitled_to`` and
``runs_as`` edges, the identity and the asset. Detective only: nothing blocks or revokes.

Truncation: a walk cut by a bound, or one that could not see every identity (an identity whose
entitlements were not collected or failed), returns ``truncated`` so PRP-105 resolves nothing:
an entitlement nobody collected is not an entitlement nobody holds.
"""

from __future__ import annotations

from typing import Any, Final

from neurosphere_contracts.policy.v1.policy_definition import (
    IdentityEntitlementParams,
    PolicyDefinition,
    PolicyRule,
)

from neurosphere_core.catalog.graph.entitlement_access import (
    CouldAccessEngine,
    CouldBudget,
    CouldQuery,
    CouldRow,
)
from neurosphere_core.catalog.labels import LabelResolver
from neurosphere_core.catalog.protocol import CatalogEntity, CatalogRepository
from neurosphere_core.detections.over_privilege.activity import has_activity
from neurosphere_core.governance.policy.rules.approval import APPROVED, subject_approval_state
from neurosphere_core.governance.policy.rules.base import (
    FindingEvidence,
    RuleBuildContext,
    RuleContext,
    RuleEvaluator,
    RuleOutcome,
    params_as,
    text_of,
)
from neurosphere_core.governance.policy.rules.scan import AppliesTo, FindingCollector

__all__ = ["KIND", "IdentityEntitlementEvaluator", "build"]

KIND: Final = "identity_entitlement"
_UNUSED_WINDOW_DEFAULT: Final = 30


class IdentityEntitlementEvaluator:
    """Evaluator of ``identity_entitlement`` over the shared "who could" walk."""

    def __init__(
        self,
        catalog: CatalogRepository,
        metrics: Any,
        *,
        labels: LabelResolver | None = None,
    ) -> None:
        self._catalog = catalog
        self._metrics = metrics
        self._labels = labels

    @property
    def kind(self) -> str:
        return KIND

    async def evaluate(
        self, ctx: RuleContext, policy: PolicyDefinition, rule: PolicyRule
    ) -> RuleOutcome:
        params = params_as(rule, IdentityEntitlementParams, KIND)
        out = FindingCollector(KIND)
        if not ctx.domain_ids or ctx.budget.expired():
            return out.outcome(ctx)
        remaining_ms = ctx.budget.remaining_ms
        if remaining_ms < 1:
            ctx.budget.mark("time_budget")
            return out.outcome(ctx)
        wanted = sorted({text_of(c) or "" for c in params.sensitivity_categories} - {""})
        unused_days = (
            int(params.unused_for_days.root) if params.unused_for_days is not None else None
        )
        engine = CouldAccessEngine(self._catalog, now=lambda: ctx.now, labels=self._labels)
        result = await engine.who_could(
            ctx.scope,
            CouldQuery(
                sensitivity_categories=wanted,
                domain_ids=list(ctx.domain_ids),
                min_access=params.access,
                plane=params.plane,
                did_window_days=unused_days or _UNUSED_WINDOW_DEFAULT,
                budget=CouldBudget(
                    max_assets=ctx.budget.remaining_subjects,
                    max_rows=ctx.budget.remaining_subjects,
                    timeout_ms=remaining_ms,
                ),
            ),
        )
        assets = {a.id: a for a in result.assets}
        applies = AppliesTo.of(rule)
        subjects: dict[str, CatalogEntity | None] = {}
        approvals: dict[str, str] = {}
        for row in result.rows:
            if not ctx.budget.take():
                break
            subject = await self._subject(ctx, row.subject_id, subjects)
            if subject is None or not applies.matches_entity(subject):
                continue
            if params.allowed_when == "agent_version_approved":
                if subject.id not in approvals:
                    approvals[subject.id] = await subject_approval_state(
                        self._catalog, ctx, subject
                    )
                if approvals[subject.id] == APPROVED:
                    continue
            if unused_days is not None and not await self._unused(ctx, row, subject, unused_days):
                continue
            held = (
                set(assets[row.asset_id].sensitivity_categories or [])
                if row.asset_id in assets
                else set()
            )
            out.add(
                subject_id=subject.id,
                subject_type=subject.entity_type,
                domain_id=row.subject_domain_id,
                evidence_class="identity_entitlement",
                evidence=(
                    FindingEvidence(kind="relation", ref=row.entitled_to_edge_id),
                    FindingEvidence(kind="relation", ref=row.runs_as_edge_id),
                    FindingEvidence(kind="catalog_entity", ref=row.identity_id),
                    FindingEvidence(kind="catalog_entity", ref=row.asset_id),
                ),
                counts={"entitlements": 1},
                categories=sorted(held & set(wanted)),
            )
        self._mark_truncation(ctx, result)
        return out.outcome(ctx)

    async def _subject(
        self, ctx: RuleContext, subject_id: str, cache: dict[str, CatalogEntity | None]
    ) -> CatalogEntity | None:
        if subject_id not in cache:
            cache[subject_id] = await self._catalog.get_entity(ctx.scope, subject_id)
        return cache[subject_id]

    async def _unused(
        self, ctx: RuleContext, row: CouldRow, subject: CatalogEntity, days: int
    ) -> bool:
        """True only when use is known to be absent AND the subject has activity evidence."""
        if row.did is not False:
            return False
        return await has_activity(self._metrics, ctx.scope.customer_id, subject, ctx.now, days)

    @staticmethod
    def _mark_truncation(ctx: RuleContext, result: Any) -> None:
        if result.truncated:
            timed_out = result.truncated_reason == "timeout_ms"
            ctx.budget.mark("time_budget" if timed_out else "source_truncated")
            return
        by_state = result.coverage.identities_by_state
        unseen = sum(by_state.get(s, 0) for s in ("not_collected", "failed", "declared_only"))
        if unseen:
            ctx.budget.mark("source_truncated")


def build(ctx: RuleBuildContext) -> RuleEvaluator | None:
    labels = getattr(ctx.access, "_labels", None)  # the label resolver the access engine uses
    return IdentityEntitlementEvaluator(
        ctx.catalog, ctx.metrics, labels=labels if isinstance(labels, LabelResolver) else None
    )
