"""Gateway enforcement: draft, record and check ``gateway_policy_apply`` (PRP-112 item 5).

The API never writes to a gateway. ``apply`` and ``remove`` compile the binding's published
policy into a :class:`GatewayEnforcementPlan` (``neurosphere_core.governance.enforcement.gateway``)
and DRAFT a ``gateway_policy_apply`` intent carrying the APIM connector's own dry-run diff (plan
digest bound in), through the one action plane, so validate, confirmation, maker-checker approval
and the executor apply as for any action (pattern ``catalog/grant_publish.py``).

* The binding must be in ``enforce`` for ``apply`` (``binding_not_enforce``) and back in
  ``audit``/``off`` for ``remove``; this module never writes ``mode`` (PRP-108's
  ``enforcement_mode_change`` does).
* Products are the grants of the binding's domain published on that gateway whose publication
  ownership is ``recorded`` (the connector re-checks every one against the publish apply record
  while it plans, ``resource_not_owned`` otherwise).
* Records (``all`` and ``remove``) are the rollback tokens of the verified, succeeded
  ``gateway_policy_apply`` intents of this binding on this gateway since its last ``remove``.
* Government, or a gateway in observe mode, is refused before anything is drafted
  (``capability_unavailable``: ``government_audit_only`` / ``gateway_observe_mode``) and the
  bindings list states why; nothing claims enforcement there.

``record`` re-reads an intent and accepts only a ``succeeded``, verified, non-dry-run
``gateway_policy_apply`` of this binding, then sets ``state`` (``applied`` after an apply,
``pending`` after a remove) with ``last_intent_id``, ``last_audit_id`` (its own audit record) and
``last_verified_at``. ``check`` dry-runs the last recorded apply and sets ``drifted`` when the
gateway no longer holds it. Verified on the in-memory APIM twin only; G17 manage is OPEN.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, cast

from neurosphere_connector.write import WriteRequest
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.policy.v1.enforcement_binding import EnforcementBinding
from neurosphere_contracts.policy.v1.policy_definition import PolicyDefinition
from neurosphere_core.actions import IntentKey, StoredIntent
from neurosphere_core.audit import AuditContext, build_after, build_before
from neurosphere_core.audit.builders import make_subject
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.catalog.protocol import EntityFilter
from neurosphere_core.catalog.repo.documents import dump
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    InvalidSchemaError,
    NeuroSphereError,
    StaleVersionError,
)
from neurosphere_core.gateway import GatewayRegistration
from neurosphere_core.governance.enforcement.gateway import (
    GATEWAY_POLICY_APPLY_KIND,
    GOVERNMENT_AUDIT_ONLY,
    MAX_PRODUCTS,
    MAX_RECORDS,
    NO_OWNED_PRODUCTS,
    VERSION_GOV_ABSENT,
    VERSION_GOV_PRESENT,
    GatewayEnforcementPlan,
    OwnedProduct,
    apply_diff,
    compile_binding,
    gateway_of_binding,
    parse_apply_diff,
)
from neurosphere_core.governance.policy import governance_policy_chain_id
from neurosphere_core.governance.policy.actions import (
    ENFORCEMENT_BINDING_ENTITY_TYPE,
    binding_canonical_id,
)
from neurosphere_core.governance.policy.store import (
    BINDING_NOT_FOUND,
    GovernancePolicyNotFoundError,
    StoredBinding,
)
from neurosphere_core.paging import PageRequest
from neurosphere_core.paging.models import MAX_PAGE_SIZE
from neurosphere_core.scope import IdentityScope

from neurosphere_api.actions.common import load_intent
from neurosphere_api.actions.dependencies import ActionPlane
from neurosphere_api.actions.models import ActionView, DraftIntentBody
from neurosphere_api.actions.service import ActionApi
from neurosphere_api.gateway.dependencies import GatewayPlane
from neurosphere_api.governance.enforcement.gateway.models import (
    BindingCheckView,
    EnforcementBindingList,
    EnforcementBindingView,
    GatewayChoiceView,
)
from neurosphere_api.governance.policy.deps import GovernancePolicyPlane
from neurosphere_api.governance.policy.service import GovernancePolicyService, principal_id_of

__all__ = [
    "GOVERNMENT_MESSAGE",
    "OBSERVE_MESSAGE",
    "TWIN_ONLY_NOTE",
    "GatewayEnforcementService",
]

GOVERNMENT_MESSAGE: Final = "Government: audit only, the gateway cannot be managed in this cloud"
OBSERVE_MESSAGE: Final = "gateway in observe mode"
TWIN_ONLY_NOTE: Final = (
    "Blocks requests for deployments outside the allow-list on NeuroSphere-owned grant products. "
    "Verified on the in-memory gateway twin only; the live gateway check (G17) is open."
)
GATEWAY_OBSERVE_MODE: Final = "gateway_observe_mode"
GATEWAY_NOT_FOUND: Final = "gateway_not_found"
INTENT_NOT_RECORDABLE: Final = "intent_not_recordable"
INTENT_SUPERSEDED: Final = "intent_superseded"
NOTHING_TO_CHECK: Final = "nothing_to_check"
POLICY_NOT_PUBLISHED: Final = "policy_not_published"
OPERATION_RECORD: Final = "govgateway.record"
OPERATION_CHECK: Final = "govgateway.check"

_GATEWAY_POINT: Final = "gateway"
_MAX_GRANT_PAGES: Final = 10
_MAX_INTENT_PAGES: Final = 20
_INTENT_PAGE: Final = 100
_MAX_GATEWAY_CHOICES: Final = 50


def _text(value: object) -> str | None:
    """The string inside a (possibly nested) generated ``RootModel``, or None."""
    while value is not None and not isinstance(value, str):
        value = getattr(value, "root", None)
    return value


def _mode(binding: EnforcementBinding) -> str:
    return _text(binding.mode) or "audit"


def _execution_token(stored: StoredIntent) -> str | None:
    execution = stored.execution
    result = execution.apply_result if execution is not None else None
    token = cast(Mapping[str, Any], result).get("rollback_token") if result else None
    return token if isinstance(token, str) and token else None


@dataclass(frozen=True, slots=True)
class _Applied:
    """One verified ``gateway_policy_apply`` of a binding, newest first in a history."""

    intent_id: str
    plan: GatewayEnforcementPlan
    token: str | None


class GatewayEnforcementService:
    """The routes' logic; ``gateways``/``catalog`` are None when this deployment lacks them."""

    def __init__(
        self,
        plane: GovernancePolicyPlane,
        *,
        gateways: GatewayPlane | None = None,
        catalog: CatalogRepository | None = None,
    ) -> None:
        self._plane = plane
        self._gateways = gateways
        self._catalog = catalog

    # -- reads -------------------------------------------------------------------------------

    async def _stored(self, scope: IdentityScope, domain: str, binding_id: str) -> StoredBinding:
        stored = await self._plane.bindings.get(scope.customer_id, binding_id)
        if stored is None or stored.retired:
            raise GovernancePolicyNotFoundError(BINDING_NOT_FOUND)
        binding = stored.binding
        if binding.cloud.root != scope.cloud or binding.domain_id.root != domain:
            raise GovernancePolicyNotFoundError(BINDING_NOT_FOUND)  # nothing about where
        return stored

    async def _choices(self, scope: IdentityScope, domain: str) -> list[GatewayChoiceView]:
        if self._gateways is None:
            return []
        page = await self._gateways.store.list(
            scope.customer_id, domain, limit=_MAX_GATEWAY_CHOICES
        )
        return [
            GatewayChoiceView(gateway_id=r.id, name=r.name, cloud=r.cloud, mode=r.mode)
            for r in page.items
        ]

    async def _registration(
        self, scope: IdentityScope, domain: str, gateway_id: str
    ) -> GatewayRegistration | None:
        if self._gateways is None:
            return None
        return await self._gateways.store.get(scope.customer_id, domain, gateway_id)

    async def view(
        self,
        scope: IdentityScope,
        domain: str,
        stored: StoredBinding,
        *,
        choices: Sequence[GatewayChoiceView] | None = None,
    ) -> EnforcementBindingView:
        base = GovernancePolicyService.binding_view(stored)
        binding = stored.binding
        view = EnforcementBindingView(
            binding=base.binding,
            etag=base.etag,
            version=base.version,
            retired=base.retired,
            capability=base.capability,
        )
        if binding.point.root != _GATEWAY_POINT:
            return view
        if binding.cloud.root != "commercial":
            return view.model_copy(update={"advisory": GOVERNMENT_MESSAGE})
        target = binding.target
        if target is None:
            found = list(choices) if choices is not None else await self._choices(scope, domain)
            return view.model_copy(update={"gateways": found, "note": TWIN_ONLY_NOTE})
        gateway_id = target.canonical_id.rsplit(":", 1)[-1]
        registration = await self._registration(scope, domain, gateway_id)
        advisory = None
        if registration is not None and registration.cloud != "commercial":
            advisory = GOVERNMENT_MESSAGE
        elif registration is not None and registration.mode != "manage":
            advisory = OBSERVE_MESSAGE
        return view.model_copy(
            update={"gateway_id": gateway_id, "advisory": advisory, "note": TWIN_ONLY_NOTE}
        )

    async def list_bindings(
        self, scope: IdentityScope, domain: str, *, point: str | None, policy_id: str | None
    ) -> EnforcementBindingList:
        stored = await self._plane.bindings.list(
            scope.customer_id, point=point, policy_id=policy_id, domain_ids=(domain,)
        )
        mine = [
            s
            for s in stored
            if s.binding.cloud.root == scope.cloud and s.binding.domain_id.root == domain
        ]
        choices = await self._choices(scope, domain) if mine else []
        return EnforcementBindingList(
            items=[await self.view(scope, domain, s, choices=choices) for s in mine]
        )

    async def get_binding(
        self, scope: IdentityScope, domain: str, binding_id: str
    ) -> EnforcementBindingView:
        return await self.view(scope, domain, await self._stored(scope, domain, binding_id))

    # -- shared plan inputs ------------------------------------------------------------------

    async def _definition(
        self, scope: IdentityScope, binding: EnforcementBinding
    ) -> PolicyDefinition:
        versions = await self._plane.policies.versions(scope.customer_id, binding.policy_id.root)
        published = [s.policy for s in versions if s.policy.status == "published"]
        if not published:
            raise InvalidSchemaError("the policy is not published", reason=POLICY_NOT_PUBLISHED)
        return max(published, key=lambda p: p.policy_version)

    async def _manageable(
        self, scope: IdentityScope, domain: str, binding: EnforcementBinding, gateway_id: str | None
    ) -> str:
        """The gateway a plan may write to, refused unless Commercial, registered and managed."""
        if binding.cloud.root != "commercial":
            raise CapabilityUnavailableError(GOVERNMENT_AUDIT_ONLY, GOVERNMENT_MESSAGE)
        gateway = gateway_of_binding(binding, gateway_id)
        if self._gateways is None:
            raise CapabilityUnavailableError(
                "gateway_registry_unavailable", "the gateway registry is not configured"
            )
        registration = await self._registration(scope, domain, gateway)
        if registration is None:
            raise GovernancePolicyNotFoundError(GATEWAY_NOT_FOUND, "no such gateway")
        if registration.cloud != "commercial":
            raise CapabilityUnavailableError(GOVERNMENT_AUDIT_ONLY, GOVERNMENT_MESSAGE)
        if registration.mode != "manage":
            raise CapabilityUnavailableError(GATEWAY_OBSERVE_MODE, OBSERVE_MESSAGE)
        return gateway

    async def _owned_products(
        self, scope: IdentityScope, domain: str, gateway_id: str
    ) -> list[OwnedProduct]:
        """Grants of ``domain`` published on ``gateway_id`` with recorded ownership."""
        if self._catalog is None:
            raise CapabilityUnavailableError("catalog_unavailable", "the catalog is not configured")
        out: list[OwnedProduct] = []
        cursor: str | None = None
        for _ in range(_MAX_GRANT_PAGES):
            page = await self._catalog.list_entities(
                scope,
                EntityFilter(entity_types=["grant"], domain_ids=[domain]),
                PageRequest(page_size=MAX_PAGE_SIZE, cursor=cursor),
            )
            for entity in page.items:
                attrs = dump(entity).get("attributes")
                attrs = cast(Mapping[str, Any], attrs) if isinstance(attrs, Mapping) else {}
                record = attrs.get("apim_apply_record")
                if (
                    attrs.get("apim_published") is True
                    and attrs.get("apim_gateway_id") == gateway_id
                    and attrs.get("apim_ownership") == "recorded"
                    and isinstance(record, str)
                    and record
                ):
                    out.append(OwnedProduct(grant_id=entity.id, apply_record=record))
            cursor = page.next_cursor
            if cursor is None or len(out) > MAX_PRODUCTS:
                break
        return out

    async def _history(
        self, actions: ActionPlane, scope: IdentityScope, domain: str, target: str, gateway: str
    ) -> list[_Applied]:
        """Verified applies of the binding on ``gateway`` since its last remove, newest first."""
        out: list[_Applied] = []
        cursor: str | None = None
        for _ in range(_MAX_INTENT_PAGES):
            page = await actions.intents.list(
                scope.customer_id, domain, state="succeeded", cursor=cursor, limit=_INTENT_PAGE
            )
            for stored in page.items:
                applied = _applied(stored, target)
                if applied is None or applied.plan.gateway_id != gateway:
                    continue
                if applied.plan.stage == "remove":
                    return out
                out.append(applied)
                if len(out) >= MAX_RECORDS:
                    return out
            cursor = page.next_cursor
            if cursor is None:
                break
        return out

    # -- drafting ----------------------------------------------------------------------------

    async def _draft(
        self,
        actions: ActionPlane,
        scope: IdentityScope,
        domain: str,
        plan: GatewayEnforcementPlan,
        *,
        idempotency_key: str,
        channel: str,
        correlation_id: str,
    ) -> tuple[ActionView, bool]:
        connector = actions.connector_for(GATEWAY_POLICY_APPLY_KIND, domain)
        if connector is None:
            raise CapabilityUnavailableError(
                "write_connector_unsupported_target",
                "no supported write connector for this action",
            )
        target = TargetRef(
            canonical_id=plan.binding_target, entity_type=ENFORCEMENT_BINDING_ENTITY_TYPE
        )
        diff = apply_diff(plan)
        planned = None
        version = VERSION_GOV_ABSENT
        # The API cannot read the gateway: the connector says which version is current.
        for version in (VERSION_GOV_ABSENT, VERSION_GOV_PRESENT):
            try:
                planned = await connector.dry_run(
                    WriteRequest(target=target, target_version=version, proposed_diff=diff)
                )
                break
            except StaleVersionError:
                continue
        if planned is None:
            raise StaleVersionError(
                "the gateway changed while planning", reason="target_version_moved"
            )
        draft = DraftIntentBody.model_validate(
            {
                "action_kind": GATEWAY_POLICY_APPLY_KIND,
                "target": target.model_dump(mode="json"),
                "target_version": version,
                "proposed_diff": planned.planned_diff.model_dump(mode="json", exclude_unset=True),
                "idempotency_key": idempotency_key,
                "channel": channel,
            }
        )
        return await ActionApi(actions).draft(
            scope, domain, draft, correlation_id, governed_route=True
        )

    async def draft_apply(
        self,
        actions: ActionPlane,
        scope: IdentityScope,
        domain: str,
        binding_id: str,
        *,
        rollout: str,
        gateway_id: str | None,
        idempotency_key: str,
        channel: str,
        correlation_id: str,
    ) -> tuple[ActionView, bool]:
        stored = await self._stored(scope, domain, binding_id)
        binding = stored.binding
        definition = await self._definition(scope, binding)
        # Compile once without I/O first: audit/off and non-allow-list policies stop here.
        try:
            compile_binding(definition, binding, [], rollout="canary", gateway_id=gateway_id)
        except InvalidSchemaError as exc:
            if exc.reason != NO_OWNED_PRODUCTS:
                raise
        gateway = await self._manageable(scope, domain, binding, gateway_id)
        products = await self._owned_products(scope, domain, gateway)
        records: list[str] = []
        if rollout == "all":
            history = await self._history(
                actions, scope, domain, binding_canonical_id(binding), gateway
            )
            records = [a.token for a in history if a.token is not None]
        plan = compile_binding(
            definition,
            binding,
            products,
            stage="apply",
            rollout="all" if rollout == "all" else "canary",
            records=records,
            gateway_id=gateway,
        )
        return await self._draft(
            actions,
            scope,
            domain,
            plan,
            idempotency_key=idempotency_key,
            channel=channel,
            correlation_id=correlation_id,
        )

    async def draft_remove(
        self,
        actions: ActionPlane,
        scope: IdentityScope,
        domain: str,
        binding_id: str,
        *,
        gateway_id: str | None,
        idempotency_key: str,
        channel: str,
        correlation_id: str,
    ) -> tuple[ActionView, bool]:
        stored = await self._stored(scope, domain, binding_id)
        binding = stored.binding
        definition = await self._definition(scope, binding)
        gateway = await self._manageable(scope, domain, binding, gateway_id)
        history = await self._history(
            actions, scope, domain, binding_canonical_id(binding), gateway
        )
        products = {p.grant_id: p for a in history for p in a.plan.products}
        plan = compile_binding(
            definition,
            binding,
            list(products.values()),
            stage="remove",
            records=[a.token for a in history if a.token is not None],
            gateway_id=gateway,
        )
        return await self._draft(
            actions,
            scope,
            domain,
            plan,
            idempotency_key=idempotency_key,
            channel=channel,
            correlation_id=correlation_id,
        )

    # -- record and check ---------------------------------------------------------------------

    async def _set_state(
        self,
        scope: IdentityScope,
        stored: StoredBinding,
        state: str,
        *,
        intent_id: str | None,
        operation: str,
        correlation_id: str,
        verified: bool,
    ) -> StoredBinding:
        """Audited ``set_state``: the before record's id becomes ``last_audit_id``."""
        binding = stored.binding
        ctx = AuditContext.from_scope(
            scope,
            correlation_id=correlation_id,
            operation=operation,
            channel="rest",
            intent_id=intent_id,
        )
        subject = make_subject(
            binding_canonical_id(binding),
            ENFORCEMENT_BINDING_ENTITY_TYPE,
            target_version=f"v{stored.version}",
            state={"state": binding.state, "mode": _mode(binding)},
        )
        chain = governance_policy_chain_id(scope.customer_id)
        before = await self._plane.audit.append(chain, build_before(ctx, subject))
        audit_id = str(before.audit_id.root)
        now = self._plane.clock()
        try:
            updated = await self._plane.bindings.set_state(
                scope.customer_id,
                binding.binding_id.root,
                state,  # type: ignore[arg-type]
                intent_id=intent_id if intent_id is not None else _text(binding.last_intent_id),
                audit_id=audit_id,
                if_match=stored.etag,
                updated_by=principal_id_of(scope),
                verified_at=now.astimezone(UTC) if verified else None,
            )
        except NeuroSphereError as exc:
            await self._plane.audit.append(
                chain,
                build_after(ctx, subject, result="failed", verified=False, detail=exc.reason),
            )
            raise
        await self._plane.audit.append(
            chain, build_after(ctx, subject, result="succeeded", verified=True, detail=state)
        )
        return updated

    async def record(
        self,
        actions: ActionPlane,
        scope: IdentityScope,
        domain: str,
        binding_id: str,
        intent_id: str,
        correlation_id: str,
    ) -> EnforcementBindingView:
        stored = await self._stored(scope, domain, binding_id)
        binding = stored.binding
        intent = await load_intent(actions, IntentKey(scope.customer_id, domain, intent_id))
        applied = _applied(intent, binding_canonical_id(binding))
        if applied is None:
            raise InvalidSchemaError(
                "the intent is not a verified gateway apply of this binding",
                reason=INTENT_NOT_RECORDABLE,
            )
        if _text(binding.last_intent_id) == intent_id:
            return await self.view(scope, domain, stored)  # replay: already recorded
        finished = intent.execution.apply_finished_at if intent.execution else None
        last = _text(binding.last_verified_at)
        if finished is not None and last is not None and finished < _parse(last):
            raise StaleVersionError(
                "a later gateway change was already recorded", reason=INTENT_SUPERSEDED
            )
        state = "applied" if applied.plan.stage == "apply" else "pending"
        updated = await self._set_state(
            scope,
            stored,
            state,
            intent_id=intent_id,
            operation=OPERATION_RECORD,
            correlation_id=correlation_id,
            verified=True,
        )
        return await self.view(scope, domain, updated)

    async def check(
        self,
        actions: ActionPlane,
        scope: IdentityScope,
        domain: str,
        binding_id: str,
        correlation_id: str,
    ) -> BindingCheckView:
        stored = await self._stored(scope, domain, binding_id)
        binding = stored.binding
        last_id = _text(binding.last_intent_id)
        if binding.state not in ("applied", "drifted") or last_id is None:
            raise InvalidSchemaError("no recorded gateway apply to check", reason=NOTHING_TO_CHECK)
        intent = await load_intent(actions, IntentKey(scope.customer_id, domain, last_id))
        applied = _applied(intent, binding_canonical_id(binding))
        if applied is None or applied.plan.stage != "apply":
            raise InvalidSchemaError("no recorded gateway apply to check", reason=NOTHING_TO_CHECK)
        await self._manageable(scope, domain, binding, applied.plan.gateway_id)
        connector = actions.connector_for(GATEWAY_POLICY_APPLY_KIND, domain)
        if connector is None:
            raise CapabilityUnavailableError(
                "write_connector_unsupported_target",
                "no supported write connector for this action",
            )
        reason: str | None = None
        try:
            result = await connector.dry_run(
                WriteRequest(
                    target=intent.intent.target,
                    target_version=VERSION_GOV_PRESENT,
                    proposed_diff=apply_diff(applied.plan),
                )
            )
            drifted = result.would_change
            reason = "gateway_differs" if drifted else None
        except StaleVersionError:
            drifted, reason = True, "governance_fragment_missing"
        except InvalidSchemaError as exc:
            drifted, reason = True, exc.reason
        wanted = "drifted" if drifted else "applied"
        updated = stored
        if wanted != binding.state or not drifted:
            updated = await self._set_state(
                scope,
                stored,
                wanted,
                intent_id=None,
                operation=OPERATION_CHECK,
                correlation_id=correlation_id,
                verified=not drifted,
            )
        return BindingCheckView(
            binding=await self.view(scope, domain, updated), drifted=drifted, reason=reason
        )


def _applied(stored: StoredIntent, target: str) -> _Applied | None:
    """``stored`` as a verified, succeeded, non-dry-run apply of ``target``, else None."""
    intent = stored.intent
    execution = stored.execution
    if (
        intent.action_kind != GATEWAY_POLICY_APPLY_KIND
        or intent.target.canonical_id != target
        or intent.target.entity_type != ENFORCEMENT_BINDING_ENTITY_TYPE
        or intent.dry_run
        or intent.state.root != "succeeded"
        or execution is None
        or execution.verify_matched is not True
    ):
        return None
    try:
        plan = parse_apply_diff(intent.proposed_diff)
    except InvalidSchemaError:
        return None
    if plan.binding_target != target:
        return None
    return _Applied(str(intent.intent_id.root), plan, _execution_token(stored))


def _parse(timestamp: str) -> datetime:
    return datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
