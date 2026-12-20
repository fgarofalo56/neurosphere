"""The ``required_attestation`` policy rule (PRP-130 item 3).

Parameters (PRP-99 ``RequiredAttestationParams``): ``attestation_kind`` and ``max_age_days``.
Subjects are the active owners (``owner_recertification``) or agents (``agent_attestation``) of
the domains the run is evaluating (``RuleContext.domain_ids``, already inside the run's derived
scope and the policy's own scope; nothing is widened here), narrowed by ``applies_to``.

A subject is fine only when it has an ``attested`` record of the kind whose ``attested_at`` is
within ``max_age_days`` of the run's clock. Everything else is a finding: no record, a stale one,
a ``pending``, ``overdue`` or ``waived`` one. ``waived`` NEVER satisfies the rule (only a PRP-105
exception suppresses a violation), and an unreadable store raises instead of reading as attested,
so the engine records a failed rule and resolves nothing. Evidence is ids and counts only.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final

from neurosphere_contracts.policy.v1.policy_definition import (
    PolicyDefinition,
    PolicyRule,
    RequiredAttestationParams,
)

from neurosphere_core.catalog.attestation.models import attestation_canonical_id, parse_ts
from neurosphere_core.catalog.attestation.store import AttestationStores
from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.governance.policy.rules.base import (
    FindingEvidence,
    RuleContext,
    RuleOutcome,
    params_as,
    text_of,
)
from neurosphere_core.governance.policy.rules.scan import AppliesTo, FindingCollector, iter_entities

__all__ = ["EVIDENCE_CLASS", "KIND", "RequiredAttestationEvaluator"]

KIND: Final = "required_attestation"
EVIDENCE_CLASS: Final = "attestation_missing"
_SUBJECT_TYPE: Final = {"owner_recertification": "owner", "agent_attestation": "agent"}


class RequiredAttestationEvaluator:
    def __init__(self, catalog: CatalogRepository, stores: AttestationStores) -> None:
        self._catalog = catalog
        self._stores = stores

    @property
    def kind(self) -> str:
        return KIND

    async def evaluate(
        self, ctx: RuleContext, policy: PolicyDefinition, rule: PolicyRule
    ) -> RuleOutcome:
        params = params_as(rule, RequiredAttestationParams, KIND)
        subject_type = _SUBJECT_TYPE[params.attestation_kind]
        cutoff = ctx.now - timedelta(days=params.max_age_days)
        applies = AppliesTo.of(rule)
        out = FindingCollector(KIND)
        if not applies.allows_type(subject_type):
            return out.outcome(ctx)
        customer = ctx.scope.customer_id
        async for entity in iter_entities(self._catalog, ctx, [subject_type]):  # type: ignore[list-item]
            if not applies.matches_entity(entity):
                continue
            domain = text_of(getattr(entity, "domain_id", None))
            if domain is None or domain not in ctx.domain_ids:
                continue
            latest = await self._stores.attestations.latest_attested(
                customer, domain, entity.id, params.attestation_kind
            )
            attested_at = (
                None
                if latest is None or latest.obligation.attestation.attested_at is None
                else parse_ts(latest.obligation.attestation.attested_at.root)
            )
            if attested_at is not None and attested_at >= cutoff:
                continue
            evidence = [FindingEvidence(kind="catalog_entity", ref=entity.id)]
            counts = {"max_age_days": params.max_age_days}
            if latest is not None:
                evidence.append(
                    FindingEvidence(
                        kind="audit_record",
                        ref=attestation_canonical_id(
                            ctx.scope.cloud, customer, latest.obligation.attestation_id
                        ),
                    )
                )
                if attested_at is not None:
                    counts["days_since"] = (ctx.now - attested_at).days
            out.add(
                subject_id=entity.id,
                subject_type=entity.entity_type,
                domain_id=domain,
                evidence_class=EVIDENCE_CLASS,
                evidence=evidence,
                counts=counts,
            )
        return out.outcome(ctx)
