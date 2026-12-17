"""Governance enforcement translator (PRP-112 item 3): ``gateway_policy_apply``.

Target kind ``enforcement_binding`` (the PRP-99 binding canonical id); the diff is the core
grammar ``replace /gateway_enforcement`` carrying a
:class:`~neurosphere_core.governance.enforcement.gateway.GatewayEnforcementPlan`. The gateway the
connector is bound to must be the plan's gateway.

Stage ``apply``:

* upserts the policy fragment ``policyFragments/ns-gov-<12 hex>`` (:func:`gov_fragment_id`)
  rendered from ``gov-model-allow.xml`` with the plan's allowed deployments;
* for every product in the plan, proves ownership first: the named apply record must be a
  succeeded grant publication of that grant on this gateway that recorded the ``ns-grant-*``
  product and its product policy ``created`` (anything else is ``resource_not_owned``; without a
  record store ``ownership_unverifiable``). It then upserts that product policy with one
  governance ``include-fragment`` added after ``<base />`` (idempotent). Customer APIs and products
  are never addressed: product names come from the grant id (``grants.publication_names``).

Stage ``remove`` undoes the apply records the plan names (each a succeeded apply of THIS binding
on this gateway, else ``ownership_record_mismatch``): it deletes the fragment only when one of
them recorded it ``created``, and restores each product policy they changed to the captured prior
document, or, when the grant changed that policy since, removes only the governance include. A
product policy that no longer exists (the grant was unpublished) counts as removed.

The desired resources depend on what the gateway holds, so this translator plans through
:meth:`GatewayPolicyTranslator.resolve` (reads), which the connector prefers over ``specs``.
``current_version`` is ``gov-fragment-present`` or ``gov-fragment-absent``: the plan digest
(payload digests and create/found expectations) and the applier's ``If-Match`` guard the rest.
"""

from __future__ import annotations

import hashlib
from typing import Any, Final

from neurosphere_connector.write import WriteRequest
from neurosphere_core.errors import CapabilityUnavailableError, InvalidSchemaError
from neurosphere_core.governance.enforcement.gateway import (
    GATEWAY_POLICY_APPLY_KIND,
    GatewayEnforcementPlan,
    parse_apply_operations,
)

from neurosphere_connector_apim_gateway.arm import ApimArm
from neurosphere_connector_apim_gateway.compare import normalize_xml
from neurosphere_connector_apim_gateway.gateway import GatewayRef
from neurosphere_connector_apim_gateway.grants import publication_names
from neurosphere_connector_apim_gateway.models import (
    ApplyRecord,
    ResourceSpec,
    ResourceType,
    StepOwnership,
)
from neurosphere_connector_apim_gateway.policies import fragment_payload
from neurosphere_connector_apim_gateway.policies.governance import render_model_allow_fragment
from neurosphere_connector_apim_gateway.policy_xml import with_gov_include, without_gov_include
from neurosphere_connector_apim_gateway.records import ApplyRecordStore

__all__ = [
    "ENFORCEMENT_ENTITY_TYPE",
    "GATEWAY_POLICY_KIND",
    "RESOURCE_NOT_OWNED",
    "VERSION_GOV_ABSENT",
    "VERSION_GOV_PRESENT",
    "GatewayPolicyTranslator",
    "gov_fragment_id",
    "gov_fragment_path",
    "render_gov_fragment",
]

ENFORCEMENT_ENTITY_TYPE: Final = "enforcement_binding"
GATEWAY_POLICY_KIND: Final = GATEWAY_POLICY_APPLY_KIND
VERSION_GOV_ABSENT: Final = "gov-fragment-absent"
VERSION_GOV_PRESENT: Final = "gov-fragment-present"
RESOURCE_NOT_OWNED: Final = "resource_not_owned"
_MISMATCH: Final = "action_kind_mismatch"


def gov_fragment_id(binding_id: str) -> str:
    """``ns-gov-`` + the first 12 hex of SHA-256 over the binding id."""
    return "ns-gov-" + hashlib.sha256(binding_id.encode("utf-8")).hexdigest()[:12]


def gov_fragment_path(binding_id: str) -> str:
    return f"policyFragments/{gov_fragment_id(binding_id)}"


def render_gov_fragment(plan: GatewayEnforcementPlan) -> str:
    """The rendered allow-list fragment of an ``apply`` plan."""
    return render_model_allow_fragment(plan.allowed_deployments)


def _bad(detail: str, reason: str) -> InvalidSchemaError:
    return InvalidSchemaError(detail, reason=reason)


def _plan(gateway: GatewayRef, request: WriteRequest) -> GatewayEnforcementPlan:
    plan = parse_apply_operations(request.proposed_diff.operations)
    cloud = request.target.canonical_id.partition(":")[0]
    if cloud != gateway.cloud.value:
        raise _bad("target cloud differs from connector", "cloud_mismatch")
    if plan.gateway_id != gateway.gateway_id:
        raise _bad("the plan names another gateway", "wrong_entity")
    if request.target.canonical_id != plan.binding_target:
        raise _bad("the plan belongs to another binding", "wrong_entity")
    return plan


def _created(record: ApplyRecord) -> set[str]:
    return {
        s.name
        for s in record.steps
        if s.operation == "upsert" and s.ownership == StepOwnership.CREATED
    }


def _policy_value(properties: dict[str, Any] | None) -> str | None:
    value = (properties or {}).get("value")
    return value if isinstance(value, str) else None


class GatewayPolicyTranslator:
    """``IntentTranslator`` for target ``enforcement_binding`` (``gateway_policy_apply``)."""

    def __init__(self, *, records: ApplyRecordStore | None = None) -> None:
        self._records = records

    @property
    def entity_types(self) -> frozenset[str]:
        return frozenset({ENFORCEMENT_ENTITY_TYPE})

    def check_kind(self, action_kind: str, request: WriteRequest) -> None:
        """Only ``gateway_policy_apply`` carries this grammar (``action_kind_mismatch``)."""
        try:
            parse_apply_operations(request.proposed_diff.operations)
        except InvalidSchemaError:
            raise _bad("the diff is not a gateway enforcement plan", _MISMATCH) from None
        if action_kind != GATEWAY_POLICY_KIND:
            raise _bad("the diff is not a plan of this action kind", _MISMATCH)

    async def current_version(
        self, arm: ApimArm, gateway: GatewayRef, request: WriteRequest
    ) -> str:
        plan = _plan(gateway, request)
        fragment = await arm.get(gov_fragment_path(plan.binding_id))
        return VERSION_GOV_PRESENT if fragment is not None else VERSION_GOV_ABSENT

    def specs(self, gateway: GatewayRef, request: WriteRequest) -> list[ResourceSpec]:
        """Not usable on its own: the desired product policies depend on what the gateway
        holds. The connector calls :meth:`resolve` instead."""
        _plan(gateway, request)
        raise CapabilityUnavailableError(
            "gateway_read_required", "gateway enforcement plans through resolve()"
        )

    async def resolve(
        self, arm: ApimArm, gateway: GatewayRef, request: WriteRequest
    ) -> list[ResourceSpec]:
        """Desired resource states for the plan, read against the live gateway."""
        plan = _plan(gateway, request)
        if self._records is None:
            raise CapabilityUnavailableError(
                "ownership_unverifiable",
                "no apply-record store: ownership of the grant products cannot be proven",
            )
        if plan.stage == "apply":
            return await self._apply_specs(arm, gateway, plan, self._records)
        return await self._remove_specs(arm, gateway, plan, self._records)

    async def _apply_specs(
        self,
        arm: ApimArm,
        gateway: GatewayRef,
        plan: GatewayEnforcementPlan,
        records: ApplyRecordStore,
    ) -> list[ResourceSpec]:
        fragment_id = gov_fragment_id(plan.binding_id)
        out = [
            ResourceSpec(
                resource_type=ResourceType.POLICY_FRAGMENT,
                name=gov_fragment_path(plan.binding_id),
                payload=fragment_payload(
                    render_gov_fragment(plan),
                    description=f"NeuroSphere governance {plan.policy_id} v{plan.policy_version}",
                ),
            )
        ]
        for product in plan.products:
            names = publication_names(product.grant_id)
            record = await records.latest(product.apply_record)
            if (
                record is None
                or record.status != "succeeded"
                or record.gateway_id != gateway.gateway_id
                or record.target != product.grant_id
                or not {names.product, names.product_policy} <= _created(record)
            ):
                raise _bad(
                    "the product is not a NeuroSphere grant publication on this gateway",
                    RESOURCE_NOT_OWNED,
                )
            current = await arm.get(names.product_policy)
            xml = _policy_value(current.properties if current is not None else None)
            if xml is None:
                raise _bad("the grant product policy is not on the gateway", RESOURCE_NOT_OWNED)
            out.append(
                ResourceSpec(
                    resource_type=ResourceType.PRODUCT_POLICY,
                    name=names.product_policy,
                    payload=fragment_payload(with_gov_include(xml, fragment_id)),
                )
            )
        return out

    async def _remove_specs(
        self,
        arm: ApimArm,
        gateway: GatewayRef,
        plan: GatewayEnforcementPlan,
        records: ApplyRecordStore,
    ) -> list[ResourceSpec]:
        fragment_id = gov_fragment_id(plan.binding_id)
        fragment = gov_fragment_path(plan.binding_id)
        delete_fragment = False
        priors: dict[str, dict[str, Any] | None] = {}
        for record_id in plan.records:
            record = await records.latest(record_id)
            if (
                record is None
                or record.status != "succeeded"
                or record.gateway_id != gateway.gateway_id
                or record.target != plan.binding_target
            ):
                raise _bad(
                    "the apply record is not a succeeded apply of this binding on this gateway",
                    "ownership_record_mismatch",
                )
            delete_fragment = delete_fragment or fragment in _created(record)
            for step in record.steps:
                if step.resource_type is not ResourceType.PRODUCT_POLICY:
                    continue
                if step.wrote and step.name not in priors:
                    priors[step.name] = step.prior
        out: list[ResourceSpec] = []
        for name in sorted(priors):
            current = await arm.get(name)
            xml = _policy_value(current.properties if current is not None else None)
            if xml is None:
                continue  # the grant was unpublished: nothing left to restore
            stripped = without_gov_include(xml, fragment_id)
            prior_xml = _policy_value(priors[name])
            # The captured prior document, unless the grant changed the policy since: then only
            # the governance include goes, and the grant's own change stays.
            restore = (
                prior_xml
                if prior_xml is not None and normalize_xml(prior_xml) == normalize_xml(stripped)
                else stripped
            )
            out.append(
                ResourceSpec(
                    resource_type=ResourceType.PRODUCT_POLICY,
                    name=name,
                    payload=fragment_payload(restore),
                )
            )
        if delete_fragment:
            out.append(
                ResourceSpec(
                    resource_type=ResourceType.POLICY_FRAGMENT, name=fragment, operation="delete"
                )
            )
        if not out:
            raise _bad("nothing of this binding is left on the gateway", "empty_plan")
        return out
