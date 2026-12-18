"""Compile a published policy and a gateway binding into a :class:`GatewayEnforcementPlan`.

Rules (PRP-112 clarifications 1 to 4 and 8):

* only a ``gateway`` binding compiles, for one gateway: its target, or the one the caller names
  when the binding has no target (``binding_not_gateway``, ``gateway_target_required``);
* the binding's policy must be the published definition given (``policy_mismatch``,
  ``policy_not_published``);
* every rule must be ``model_allow_list`` (``rule_kind_not_gateway``): no other PRP-99 kind has a
  gateway meaning here;
* stage ``apply`` needs the binding in ``enforce`` (``binding_not_enforce``: a binding in
  ``audit`` or ``off`` never writes to the gateway, detection stays with the PRP-105 evaluator);
  stage ``remove`` needs it back in ``audit`` or ``off`` (``binding_still_enforced``);
* Government is audit only (``government_audit_only``), never rerouted to Commercial;
* the allowed deployments are the names of ``allowed_deployment_ids`` (the last segment of the
  canonical id), intersected across rules, each in the binding's own cloud and customer
  (``deployment_out_of_scope``) and matching the name grammar (``deployment_name_invalid``). Model
  name and version entries cannot be enforced at the gateway (a request names a deployment, not a
  model: ``ENFORCEMENT-VERIFICATION.md`` row 3); they are carried for display and stay audit-only;
* the first apply of a binding is a ``canary`` on exactly one product; ``all`` needs an earlier
  verified apply (``canary_required``).

The plan is deterministic for the same inputs (sorted, de-duplicated) and bounded.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Final

from neurosphere_contracts.policy.v1.enforcement_binding import EnforcementBinding
from neurosphere_contracts.policy.v1.policy_definition import (
    ModelAllowListParams,
    PolicyDefinition,
)

from neurosphere_core.errors import CapabilityUnavailableError, InvalidSchemaError
from neurosphere_core.governance.enforcement.gateway.plan import (
    DEPLOYMENT_NAME_PATTERN,
    GATEWAY_ID_PATTERN,
    MAX_PRODUCTS,
    MODEL_NAME_PATTERN,
    AllowedModelRef,
    GatewayEnforcementPlan,
    OwnedProduct,
    Rollout,
    Stage,
)
from neurosphere_core.governance.policy.actions import binding_canonical_id

__all__ = [
    "ALLOW_LIST_EMPTY",
    "BINDING_NOT_ENFORCE",
    "BINDING_NOT_GATEWAY",
    "BINDING_STILL_ENFORCED",
    "CANARY_REQUIRED",
    "DEPLOYMENT_NAME_INVALID",
    "DEPLOYMENT_OUT_OF_SCOPE",
    "GATEWAY_TARGET_REQUIRED",
    "GOVERNMENT_AUDIT_ONLY",
    "MODEL_ALLOW_LIST",
    "NO_OWNED_PRODUCTS",
    "POLICY_MISMATCH",
    "POLICY_NOT_PUBLISHED",
    "RULE_KIND_NOT_GATEWAY",
    "compile_binding",
    "deployment_name",
    "gateway_of_binding",
]

MODEL_ALLOW_LIST: Final = "model_allow_list"
BINDING_NOT_GATEWAY: Final = "binding_not_gateway"
GATEWAY_TARGET_REQUIRED: Final = "gateway_target_required"
POLICY_MISMATCH: Final = "policy_mismatch"
POLICY_NOT_PUBLISHED: Final = "policy_not_published"
RULE_KIND_NOT_GATEWAY: Final = "rule_kind_not_gateway"
BINDING_NOT_ENFORCE: Final = "binding_not_enforce"
BINDING_STILL_ENFORCED: Final = "binding_still_enforced"
GOVERNMENT_AUDIT_ONLY: Final = "government_audit_only"
DEPLOYMENT_OUT_OF_SCOPE: Final = "deployment_out_of_scope"
DEPLOYMENT_NAME_INVALID: Final = "deployment_name_invalid"
ALLOW_LIST_EMPTY: Final = "allow_list_empty"
NO_OWNED_PRODUCTS: Final = "no_owned_products"
CANARY_REQUIRED: Final = "canary_required"
_TOO_MANY: Final = "too_many_products"

_GATEWAY: Final = re.compile(GATEWAY_ID_PATTERN)
_DEPLOYMENT: Final = re.compile(DEPLOYMENT_NAME_PATTERN)
_MODEL: Final = re.compile(MODEL_NAME_PATTERN)


def _bad(reason: str, detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(detail, reason=reason)


def gateway_of_binding(binding: EnforcementBinding, gateway_id: str | None = None) -> str:
    """The gateway a plan for ``binding`` writes to.

    A binding with a target names its gateway (``gateway_id``, when given, must be that one). A
    binding without a target (what the PRP-105 lifecycle creates) covers every gateway of its
    domain, so the caller names one; the route checks it is registered in the binding's domain.
    Anything else is ``gateway_target_required``.
    """
    if binding.point.root != "gateway":
        raise _bad(BINDING_NOT_GATEWAY, "the binding is not on the gateway point")
    target = binding.target
    if target is not None:
        tail = target.canonical_id.rsplit(":", 1)[-1]
        if not _GATEWAY.fullmatch(tail) or (gateway_id is not None and gateway_id != tail):
            raise _bad(GATEWAY_TARGET_REQUIRED, "the binding targets another gateway")
        return tail
    if gateway_id is None or not _GATEWAY.fullmatch(gateway_id):
        raise _bad(GATEWAY_TARGET_REQUIRED, "name the registered gateway to enforce on")
    return gateway_id


def deployment_name(canonical_id: str, *, cloud: str, customer_id: str) -> str:
    """The deployment name a gateway request carries, from an allowed deployment canonical id."""
    if not canonical_id.startswith(f"{cloud}:{customer_id}:"):
        raise _bad(DEPLOYMENT_OUT_OF_SCOPE, "an allowed deployment is outside the binding's scope")
    name = canonical_id.rsplit(":", 1)[-1].rsplit("/", 1)[-1]
    if not _DEPLOYMENT.fullmatch(name):
        raise _bad(DEPLOYMENT_NAME_INVALID, "an allowed deployment has no usable name")
    return name


def _text(value: object) -> str:
    """The string inside (possibly nested) generated ``RootModel`` wrappers."""
    while not isinstance(value, str):
        value = getattr(value, "root")  # noqa: B009 - generated RootModel nesting
    return value


def _allow_lists(
    definition: PolicyDefinition, *, cloud: str, customer_id: str
) -> tuple[tuple[AllowedModelRef, ...], tuple[str, ...], tuple[str, ...]]:
    models: dict[tuple[str, str | None], AllowedModelRef] = {}
    ids: set[str] = set()
    names: set[str] | None = None
    for rule in definition.rules:
        if rule.kind.root != MODEL_ALLOW_LIST or not isinstance(rule.params, ModelAllowListParams):
            raise _bad(RULE_KIND_NOT_GATEWAY, "only model_allow_list rules compile to the gateway")
        for entry in rule.params.allowed_models or []:
            if not _MODEL.fullmatch(entry.model_name) or (
                entry.model_version is not None and not _MODEL.fullmatch(entry.model_version)
            ):
                raise _bad(DEPLOYMENT_NAME_INVALID, "an allowed model has an unusable name")
            ref = AllowedModelRef(model_name=entry.model_name, model_version=entry.model_version)
            models[(ref.model_name, ref.model_version)] = ref
        rule_ids = [_text(c) for c in rule.params.allowed_deployment_ids or []]
        rule_names = {deployment_name(c, cloud=cloud, customer_id=customer_id) for c in rule_ids}
        ids.update(rule_ids)
        # Every rule must allow a deployment: the gateway list is the intersection.
        names = rule_names if names is None else names & rule_names
    ordered = tuple(models[k] for k in sorted(models, key=lambda k: (k[0], k[1] or "")))
    return ordered, tuple(sorted(ids)), tuple(sorted(names or ()))


def _products(owned: Iterable[OwnedProduct], rollout: Rollout) -> tuple[OwnedProduct, ...]:
    unique = {p.grant_id: p for p in owned}
    if len(unique) > MAX_PRODUCTS:
        raise _bad(_TOO_MANY, "too many grant products on one binding")
    ordered = tuple(unique[g] for g in sorted(unique))
    return ordered[:1] if rollout == "canary" else ordered


def compile_binding(
    definition: PolicyDefinition,
    binding: EnforcementBinding,
    owned_products: Sequence[OwnedProduct],
    *,
    stage: Stage = "apply",
    rollout: Rollout = "canary",
    records: Sequence[str] = (),
    gateway_id: str | None = None,
) -> GatewayEnforcementPlan:
    """The plan for ``stage`` of ``binding`` (see the module rules); pure, no I/O."""
    gateway_id = gateway_of_binding(binding, gateway_id)
    if (
        binding.policy_id.root != definition.policy_id.root
        or binding.customer_id.root != definition.customer_id.root
        or binding.domain_id.root != definition.domain_id.root
        or binding.cloud.root != definition.cloud.root
    ):
        raise _bad(POLICY_MISMATCH, "the binding belongs to another policy")
    if definition.status != "published":
        raise _bad(POLICY_NOT_PUBLISHED, "only a published policy compiles")
    cloud = binding.cloud.root
    if cloud != "commercial":
        raise CapabilityUnavailableError(
            GOVERNMENT_AUDIT_ONLY,
            "Government: audit only, the gateway cannot be managed in this cloud",
        )
    mode = binding.mode.root if binding.mode is not None else "audit"
    customer = binding.customer_id.root
    models, ids, names = _allow_lists(definition, cloud=cloud, customer_id=customer)
    unique_records = tuple(dict.fromkeys(records))
    if stage == "apply":
        if mode != "enforce":
            raise _bad(BINDING_NOT_ENFORCE, "the binding is not in enforce mode")
        if not names:
            raise _bad(ALLOW_LIST_EMPTY, "no deployment is allowed on the gateway")
        if rollout == "all" and not unique_records:
            raise _bad(CANARY_REQUIRED, "the first apply of a binding is a canary on one product")
        products = _products(owned_products, rollout)
        if not products:
            raise _bad(NO_OWNED_PRODUCTS, "no NeuroSphere-owned grant product on this gateway")
    else:
        if mode == "enforce":
            raise _bad(BINDING_STILL_ENFORCED, "return the binding to audit or off first")
        if not unique_records:
            raise _bad("nothing_to_remove", "no verified gateway apply of this binding")
        products = _products(owned_products, "all")
    return GatewayEnforcementPlan(
        binding_id=binding.binding_id.root,
        binding_target=binding_canonical_id(binding),
        policy_id=definition.policy_id.root,
        policy_version=definition.policy_version,
        gateway_id=gateway_id,
        stage=stage,
        rollout=rollout if stage == "apply" else "all",
        products=products,
        allowed_models=models,
        allowed_deployment_ids=ids,
        allowed_deployments=names,
        records=unique_records,
    )
