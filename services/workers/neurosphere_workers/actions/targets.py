"""``action_kind`` (and target kind) -> write connector resolution for the executor.

An intent names an ``action_kind``; the executor maps it to a connector manifest name with a
small table, refined by the target's ``entity_type`` through core's ``TARGET_KIND_CONNECTORS``
(PRP-34: a ``model_deployment_swap`` on an ``apim_backend`` and a ``budget_cap_change`` on a
``grant`` reach the APIM gateway connector; the same swap on a Foundry ``model_deployment`` keeps
its Foundry mapping), and looks the connector up in the injected PRP-09
:class:`WriteTargetRegistry` (which already refuses advisory and write-less connectors at
registration). Resolution additionally requires the connector's manifest to list the
``action_kind`` in ``write_support.actions`` and the connector to report ``advisory=False`` at
run time. Anything else is ``capability_unavailable`` and the executor fails the intent WITHOUT a
connector call (the API should never let such an intent reach ``executing``; this is defence in
depth).

:func:`check_gateway_binding` is the extra check for the APIM gateway connector (PRP-34 item 2
review): the connector is bound to ONE registered gateway, but a ``WriteRequest`` carries no
domain, so the executor asserts the gateway is registered in the intent's own domain before any
connector call (``gateway_domain_mismatch``; an unknown gateway is ``gateway_not_registered``).
With the intent at hand it also ties the diff grammar to the action kind through the connector's
``check_action`` (PRP-34 item 10: ``WriteRequest`` carries no kind, so e.g. a ``remove`` stage
under ``mcp_server_publish`` or an unpublish diff under ``grant_publish`` is refused here,
``action_kind_mismatch``, before any connector call).

:func:`check_gateway_enforcement` is the execution-time precondition of ``gateway_policy_apply``
(PRP-112 review): it re-reads the binding and its published policy and requires the intent's
plan to equal :func:`compile_binding` over them (``apply`` needs the binding in ``enforce``,
``remove`` needs ``audit``/``off``). The draft route checks the same, but a binding can change
between approval and execution, and the connector never reads the binding.
"""

from __future__ import annotations

import builtins
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Protocol

from neurosphere_connector.write import WriteConnector, WriteRequest, WriteTargetRegistry
from neurosphere_contracts.actions.v1.action_intent import ActionIntent
from neurosphere_contracts.policy.v1.policy_definition import PolicyDefinition
from neurosphere_core.actions.targets import (
    ACTION_CONNECTORS,
    APIM_GATEWAY_CONNECTOR,
    TARGET_KIND_CONNECTORS,
)
from neurosphere_core.errors import CapabilityUnavailableError, InvalidSchemaError
from neurosphere_core.gateway.mode import GATEWAY_NOT_REGISTERED
from neurosphere_core.gateway.models import GATEWAY_ID_PATTERN
from neurosphere_core.gateway.store import GatewayModeLookup
from neurosphere_core.governance.enforcement.gateway import (
    ALLOW_LIST_EMPTY,
    BINDING_NOT_ENFORCE,
    BINDING_NOT_GATEWAY,
    BINDING_STILL_ENFORCED,
    CANARY_REQUIRED,
    DEPLOYMENT_NAME_INVALID,
    DEPLOYMENT_OUT_OF_SCOPE,
    GATEWAY_POLICY_APPLY_KIND,
    GATEWAY_TARGET_REQUIRED,
    GOVERNMENT_AUDIT_ONLY,
    NO_OWNED_PRODUCTS,
    POLICY_MISMATCH,
    POLICY_NOT_PUBLISHED,
    RULE_KIND_NOT_GATEWAY,
    compile_binding,
    parse_apply_diff,
)
from neurosphere_core.governance.policy.actions import binding_canonical_id
from neurosphere_core.governance.policy.store import (
    BINDING_NOT_FOUND,
    StoredBinding,
    StoredPolicy,
)

__all__ = [
    "ACTION_KIND_MISMATCH",
    "DEFAULT_ACTION_CONNECTORS",
    "GATEWAY_DOMAIN_MISMATCH",
    "GATEWAY_ENFORCEMENT_REASONS",
    "GATEWAY_LOOKUP_UNCONFIGURED",
    "GatewayEnforcementSources",
    "check_gateway_binding",
    "check_gateway_enforcement",
    "connector_name",
    "resolve_connector",
]

#: The ONE action-kind table lives in core (item 4); this is an alias of that same object.
#: Extend by passing a mapping to the executor.
DEFAULT_ACTION_CONNECTORS: Final[Mapping[str, str]] = ACTION_CONNECTORS
GATEWAY_DOMAIN_MISMATCH: Final = "gateway_domain_mismatch"
GATEWAY_LOOKUP_UNCONFIGURED: Final = "gateway_lookup_unconfigured"
ACTION_KIND_MISMATCH: Final = "action_kind_mismatch"
_GATEWAY_ID: Final = re.compile(GATEWAY_ID_PATTERN)


def _unavailable(detail: str, reason: str = "capability_unavailable") -> CapabilityUnavailableError:
    return CapabilityUnavailableError(reason, detail)


def connector_name(
    table: Mapping[str, str], action_kind: str, target_kind: str | None = None
) -> str | None:
    """Manifest name for ``action_kind`` on ``target_kind``; only kinds in ``table`` resolve."""
    name = table.get(action_kind)
    if name is None or target_kind is None:
        return name
    return TARGET_KIND_CONNECTORS.get(target_kind, name)


def resolve_connector(
    registry: WriteTargetRegistry,
    table: Mapping[str, str],
    action_kind: str,
    target_kind: str | None = None,
    *,
    target_key: str | None = None,
) -> WriteConnector:
    """The connector that executes ``action_kind`` on ``target_kind``, or unavailable.

    ``target_key`` is the intent's domain id (PRP-54): the registry may hold one connector of
    a kind per domain. Without a registered connector for that domain the intent is advisory.
    """
    name = connector_name(table, action_kind, target_kind)
    if name is None:
        raise _unavailable("no write connector is mapped to this action kind")
    if not registry.supports(name, action_kind, target_key=target_key):
        raise _unavailable("the mapped connector is not a write target for this action")
    connector = registry.get(name, target_key=target_key)
    if connector.advisory or connector.manifest.advisory:
        raise _unavailable("the mapped connector is advisory")
    return connector


def _bound_gateway_id(connector: WriteConnector) -> str:
    gateway_id = getattr(getattr(connector, "gateway", None), "gateway_id", None)
    if not isinstance(gateway_id, str) or not _GATEWAY_ID.fullmatch(gateway_id):
        raise _unavailable("the APIM connector is not bound to a gateway", "gateway_unresolved")
    return gateway_id


async def check_gateway_binding(
    connector: WriteConnector,
    lookup: GatewayModeLookup | None,
    *,
    customer_id: str,
    domain_id: str,
    intent: ActionIntent | None = None,
) -> None:
    """Refuse an APIM connector whose gateway is not registered in the intent's domain, or
    (given ``intent``) whose diff grammar does not belong to the intent's action kind.

    No-op for every other connector. Fails closed: without a gateway lookup an APIM intent never
    runs (``gateway_lookup_unconfigured``). A store outage propagates (the pass is deferred). A
    grammar refusal is final (``action_kind_mismatch``), never retried.
    """
    if connector.manifest.name != APIM_GATEWAY_CONNECTOR:
        return
    if lookup is None:
        raise _unavailable("the gateway registry is not wired", GATEWAY_LOOKUP_UNCONFIGURED)
    registration = await lookup.find(customer_id, _bound_gateway_id(connector))
    if registration is None:
        raise _unavailable(
            "the gateway is not registered for this customer", GATEWAY_NOT_REGISTERED
        )
    if registration.domain_id != domain_id:
        raise _unavailable(
            "the gateway is registered in another domain than the intent", GATEWAY_DOMAIN_MISMATCH
        )
    check = getattr(connector, "check_action", None)
    if intent is None or not callable(check):
        return
    request = WriteRequest(
        target=intent.target,
        target_version=intent.target_version,
        proposed_diff=intent.proposed_diff,
    )
    try:
        check(intent.action_kind, request)
    except InvalidSchemaError:
        raise _unavailable(
            "the diff does not belong to the intent's action kind", ACTION_KIND_MISMATCH
        ) from None


class _BindingReader(Protocol):
    async def get(self, customer_id: str, binding_id: str) -> StoredBinding | None: ...


class _PolicyReader(Protocol):
    async def versions(
        self, customer_id: str, policy_id: str, *, limit: int = 100
    ) -> builtins.list[StoredPolicy]: ...


@dataclass(frozen=True, slots=True)
class GatewayEnforcementSources:
    """The PRP-105 policy and binding stores the gateway enforcement precondition reads."""

    policies: _PolicyReader
    bindings: _BindingReader


#: Closed reasons :func:`check_gateway_enforcement` refuses with (all final, never retried).
GATEWAY_ENFORCEMENT_REASONS: Final = frozenset(
    {
        ALLOW_LIST_EMPTY,
        BINDING_NOT_ENFORCE,
        BINDING_NOT_FOUND,
        BINDING_NOT_GATEWAY,
        BINDING_STILL_ENFORCED,
        CANARY_REQUIRED,
        DEPLOYMENT_NAME_INVALID,
        DEPLOYMENT_OUT_OF_SCOPE,
        GATEWAY_TARGET_REQUIRED,
        GOVERNMENT_AUDIT_ONLY,
        NO_OWNED_PRODUCTS,
        POLICY_MISMATCH,
        POLICY_NOT_PUBLISHED,
        RULE_KIND_NOT_GATEWAY,
        "nothing_to_remove",
    }
)


async def _published(
    sources: GatewayEnforcementSources, customer_id: str, policy_id: str
) -> PolicyDefinition:
    versions = await sources.policies.versions(customer_id, policy_id)
    published = [s.policy for s in versions if s.policy.status == "published"]
    if not published:
        raise _unavailable("the binding's policy is not published", POLICY_NOT_PUBLISHED)
    return max(published, key=lambda p: p.policy_version)


async def check_gateway_enforcement(
    intent: ActionIntent,
    sources: GatewayEnforcementSources | None,
    *,
    customer_id: str,
    domain_id: str,
) -> None:
    """Refuse a ``gateway_policy_apply`` whose plan is not what the binding compiles to NOW.

    No-op for every other kind. Fails closed without ``sources`` (``gateway_lookup_unconfigured``).
    Re-reads the binding (in the intent's domain, not retired) and its latest published policy and
    compiles them with the plan's own gateway, stage, rollout, products and records: the binding
    mode (``binding_not_enforce`` / ``binding_still_enforced``) and every policy-derived field
    (allow-list, models, policy version) must match, otherwise ``policy_mismatch``. Products and
    records are re-checked by the connector against its apply records while it plans. A store
    outage propagates (the pass is deferred).
    """
    if intent.action_kind != GATEWAY_POLICY_APPLY_KIND:
        return
    if sources is None:
        raise _unavailable(
            "the policy and binding stores are not wired", GATEWAY_LOOKUP_UNCONFIGURED
        )
    try:
        plan = parse_apply_diff(intent.proposed_diff)
    except InvalidSchemaError:
        raise _unavailable(
            "the diff is not a gateway enforcement plan", ACTION_KIND_MISMATCH
        ) from None
    stored = await sources.bindings.get(customer_id, plan.binding_id)
    binding = stored.binding if stored is not None and not stored.retired else None
    if (
        binding is None
        or binding.domain_id.root != domain_id
        or binding_canonical_id(binding) != plan.binding_target
        or intent.target.canonical_id != plan.binding_target
    ):
        raise _unavailable("no such binding in the intent's domain", BINDING_NOT_FOUND)
    definition = await _published(sources, customer_id, binding.policy_id.root)
    try:
        expected = compile_binding(
            definition,
            binding,
            plan.products,
            stage=plan.stage,
            rollout=plan.rollout,
            records=plan.records,
            gateway_id=plan.gateway_id,
        )
    except (InvalidSchemaError, CapabilityUnavailableError) as exc:
        reason = exc.reason if exc.reason in GATEWAY_ENFORCEMENT_REASONS else POLICY_MISMATCH
        raise _unavailable("the binding no longer compiles to this plan", reason) from None
    if expected != plan:
        raise _unavailable("the plan differs from the binding's published policy", POLICY_MISMATCH)
