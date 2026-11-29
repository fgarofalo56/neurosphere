"""Read-only registration checks and audited intent drafting; no entity mutation."""

from neurosphere_contracts.actions.v1.action_intent import EvidenceRef
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_core.actions.platform_control.agent_version import agent_version_target
from neurosphere_core.audit import AuditContext, build_after, build_before, run_audited_mutation
from neurosphere_core.audit.builders import make_subject
from neurosphere_core.audit.chains import domain_audit_chain_id
from neurosphere_core.catalog.approval import (
    RegistrationCheck,
    approval_block,
    build_approve_diff,
    build_suspend_diff,
)
from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.catalog.repo.documents import entity_domain
from neurosphere_core.errors import DependencyTransientError, ForbiddenError, InvalidSchemaError
from neurosphere_core.scope import IdentityScope

from neurosphere_api.actions.common import action_view
from neurosphere_api.actions.dependencies import ActionPlane
from neurosphere_api.actions.models import ActionView, DraftIntentBody
from neurosphere_api.actions.service import ActionApi
from neurosphere_api.governance.policy.deps import GovernancePolicyPlane

from .models import ApprovalStatus, PendingApprovals, SubmitBody, SuspendBody

_KINDS = {"agent_version_approve", "agent_version_suspend"}
_OPEN = {"drafted", "validated", "awaiting_confirmation", "awaiting_approval", "executing"}


class ApprovalService:
    def __init__(
        self, repository: CatalogRepository, actions: ActionPlane, governance: GovernancePolicyPlane
    ) -> None:
        self.repository = repository
        self.actions = actions
        self.governance = governance

    async def entity(self, scope: IdentityScope, domain: str, entity_id: str) -> AgentVersion:
        parts = entity_id.split(":", 4)
        if len(parts) == 5 and parts[0] != scope.cloud:
            raise ForbiddenError(
                "target crosses deployment cloud", reason="cloud_boundary_mismatch"
            )
        entity = await self.repository.get_entity(scope, entity_id)
        if (
            not isinstance(entity, AgentVersion)
            or entity.domain_id.root != domain
            or entity.customer_id.root != scope.customer_id
        ):
            raise ForbiddenError("agent version outside scope", reason="target_out_of_scope")
        return entity

    async def submit(
        self,
        scope: IdentityScope,
        domain: str,
        entity_id: str,
        body: SubmitBody,
        correlation_id: str,
    ) -> tuple[ActionView, bool]:
        entity = await self.entity(scope, domain, entity_id)
        check = await RegistrationCheck(self.governance.decider).run(
            scope, entity, now=self.actions.now()
        )
        if check.blocked:
            raise InvalidSchemaError(
                "enforced registration rule failed", reason="registration_blocked"
            )
        draft = DraftIntentBody(
            action_kind="agent_version_approve",
            target=agent_version_target(entity),
            target_version=entity.etag.root,
            proposed_diff=build_approve_diff(
                entity.lifecycle_status.root,
                policy_id=check.policy_id,
                policy_version=check.policy_version,
            ),
            idempotency_key=body.idempotency_key,
            channel=body.channel,
        )
        context = AuditContext.from_scope(
            scope,
            correlation_id=correlation_id,
            operation="catalog.approval.submit",
            channel=body.channel,
        )
        subject = make_subject(entity.id, "agent_version", target_version=entity.etag.root)
        return await run_audited_mutation(
            self.governance.audit,
            domain_audit_chain_id(scope.customer_id, domain),
            before=build_before(context, subject),
            mutate=lambda: ActionApi(self.actions).draft(
                scope, domain, draft, correlation_id, prerequisite_results=check.results
            ),
            after=lambda _: build_after(
                context, subject, result="succeeded", verified=True, detail="neurosphere_state"
            ),
            on_error=lambda _: build_after(
                context, subject, result="failed", verified=False, detail="draft_failed"
            ),
        )

    async def suspend(
        self,
        scope: IdentityScope,
        domain: str,
        entity_id: str,
        body: SuspendBody,
        correlation_id: str,
    ) -> tuple[ActionView, bool]:
        entity = await self.entity(scope, domain, entity_id)
        evidence = []
        for canonical in body.evidence:
            parts = canonical.split(":", 4)
            visible = False
            if len(parts) == 5 and parts[:2] == [scope.cloud, scope.customer_id]:
                if parts[2:4] == ["neurosphere", "policy_violation"]:
                    stored = await self.governance.violations.get(
                        scope.customer_id, domain, parts[4]
                    )
                    visible = stored is not None and stored.violation.cloud.root == scope.cloud
                else:
                    referenced = await self.repository.get_entity(scope, canonical)
                    visible = (
                        referenced is not None
                        and entity_domain(referenced.model_dump(mode="json")) == domain
                    )
            if not visible:
                raise ForbiddenError(
                    "evidence outside target scope", reason="evidence_out_of_scope"
                )
            evidence.append(
                EvidenceRef(
                    evidence_id=canonical,
                    ref=canonical,
                    kind="policy" if parts[3] == "policy_violation" else "catalog_entity",
                    observed_at=None,
                )
            )
        return await ActionApi(self.actions).draft(
            scope,
            domain,
            DraftIntentBody(
                action_kind="agent_version_suspend",
                target=agent_version_target(entity),
                target_version=entity.etag.root,
                proposed_diff=build_suspend_diff(entity.lifecycle_status.root, body.reason_code),
                evidence=evidence,
                idempotency_key=body.idempotency_key,
                channel=body.channel,
            ),
            correlation_id,
        )

    async def pending(
        self, scope: IdentityScope, domain: str, *, cursor: str | None, limit: int
    ) -> PendingApprovals:
        page = await self.actions.intents.list(
            scope.customer_id, domain, cursor=cursor, limit=limit
        )
        return PendingApprovals(
            items=[
                action_view(self.actions, s)
                for s in page.items
                if s.intent.action_kind in _KINDS and s.state in _OPEN
            ],
            next_cursor=page.next_cursor,
        )

    async def status(self, scope: IdentityScope, domain: str, entity_id: str) -> ApprovalStatus:
        entity = await self.entity(scope, domain, entity_id)
        check = await RegistrationCheck(self.governance.decider).run(
            scope, entity, now=self.actions.now()
        )
        matching = []
        cursor = None
        for _ in range(20):
            page = await self.actions.intents.list(
                scope.customer_id, domain, limit=100, cursor=cursor
            )
            matching.extend(
                s
                for s in page.items
                if s.intent.action_kind in _KINDS
                and s.intent.target.canonical_id == entity.id
                and s.state in _OPEN
            )
            cursor = page.next_cursor
            if cursor is None:
                break
        else:
            raise DependencyTransientError(
                "approval status exceeds read budget", reason="approval_status_budget_exceeded"
            )
        latest = max(matching, key=lambda s: s.intent.created_at.root, default=None)
        return ApprovalStatus(
            entity_id=entity.id,
            approval=approval_block(entity),
            open_intent=None if latest is None else action_view(self.actions, latest),
            mode=check.mode,
            prerequisite_results=list(check.results),
        )
