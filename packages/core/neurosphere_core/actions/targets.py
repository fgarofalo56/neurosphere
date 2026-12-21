"""Which write connector backs an ``action_kind`` (PRP-17 item 4, delta D5; PRP-34 item 2).

:data:`ACTION_CONNECTORS` is the ONE table from action kind to connector manifest name. A kind
that is not in the table, or whose connector is not registered as a write target, or whose
registered connector does not declare the action, resolves to ``None``: the intent is advisory.
It may be drafted, validated and reviewed, but it never executes and nothing is changed anywhere
to stand in for the change (no catalog metadata edit).

:data:`TARGET_KIND_CONNECTORS` refines that table by the target's ``entity_type`` for target
kinds that only one connector can change: a ``model_deployment_swap`` against an ``apim_backend``
is executed by the APIM gateway connector, while the same kind against a Foundry
``model_deployment`` keeps its Foundry mapping. An override applies only to kinds that are in
:data:`ACTION_CONNECTORS` (an unknown kind stays advisory whatever its target).

Connector-agnostic: core never imports ``neurosphere_connector``. :class:`WriteTargetSource` is
the structural shape of ``neurosphere_connector.write.WriteTargetRegistry`` (``supports`` plus
``get``), which only ever holds connectors with real write support (it rejects advisory ones at
registration), so "not registered" is exactly "read-only or unsupported".
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, Protocol, cast, runtime_checkable

__all__ = [
    "ACTION_CONNECTORS",
    "APIM_GATEWAY_CONNECTOR",
    "DEPLOY_ACTION_CONNECTORS",
    "DEPLOY_CONNECTOR",
    "FOUNDRY_SWAP_CONNECTOR",
    "GITHUB_ISSUES_CONNECTOR",
    "PLATFORM_CONTROL_ACTION_KINDS",
    "PLATFORM_CONTROL_CONNECTOR",
    "PURVIEW_LINEAGE_CONNECTOR",
    "TARGET_KIND_CONNECTORS",
    "UNITY_LINEAGE_CONNECTOR",
    "KeyedWriteTargetSource",
    "WriteTargetSource",
    "connector_name_for",
    "connector_names_for",
    "resolve_write_target",
    "resolve_write_targets",
]

FOUNDRY_SWAP_CONNECTOR: Final = "foundry-model-swap"
APIM_GATEWAY_CONNECTOR: Final = "apim-gateway"

DEPLOY_CONNECTOR: Final = "deploy-orchestrator"

#: PRP-121: lineage push-back. The Unity connector is built but registered only after its REST
#: paths are verified (docs/connectors/verification/unity-catalog.md); the Purview name is never
#: registered (Purview data governance is retiring, owner decision 2026-12-18), so its intents
#: stay advisory.
UNITY_LINEAGE_CONNECTOR: Final = "unity-catalog-lineage-push"
PURVIEW_LINEAGE_CONNECTOR: Final = "purview-lineage-push"

#: PRP-133: the ticket write connector (``connectors/reference/github-issues``).
GITHUB_ISSUES_CONNECTOR: Final = "github-issues"

#: PRP-108: the write target for NeuroSphere's own governed state ("NeuroSphere state change").
PLATFORM_CONTROL_CONNECTOR: Final = "platform-control"
#: The governance action kinds it executes; approval required, self-approval always forbidden
#: (``neurosphere_core.admin.platform.review_policy.PINNED_NO_SELF_APPROVAL``).
PLATFORM_CONTROL_ACTION_KINDS: Final[frozenset[str]] = frozenset(
    {
        "agent_version_approve",
        "agent_version_suspend",
        "capture_policy_change",
        "governance_policy_publish",
        "enforcement_mode_change",
    }
)

#: PRP-08 item 14: deploy apply / uninstall-preview kinds -> the deploy write connector. A test
#: pins these strings to ``neurosphere_workers.actions.deploy`` (core never imports workers). The
#: connector is registered only when ``NS_DEPLOY_APPLY_ENABLED`` is set; otherwise these intents
#: stay advisory.
DEPLOY_ACTION_CONNECTORS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "deploy_plan_apply": DEPLOY_CONNECTOR,
        "deploy_uninstall": DEPLOY_CONNECTOR,
    }
)

#: action_kind -> write connector manifest name. Add a row only for a shipped write connector.
ACTION_CONNECTORS: Final[Mapping[str, str]] = MappingProxyType(
    {
        **DEPLOY_ACTION_CONNECTORS,
        "model_deployment_swap": FOUNDRY_SWAP_CONNECTOR,
        # PRP-34: the APIM AI gateway write connector (Clarification 10) and the audited
        # observe -> manage switch (item 2).
        "budget_cap_change": APIM_GATEWAY_CONNECTOR,
        "grant_publish": APIM_GATEWAY_CONNECTOR,
        "grant_unpublish": APIM_GATEWAY_CONNECTOR,
        "mcp_server_publish": APIM_GATEWAY_CONNECTOR,
        "mcp_server_unpublish": APIM_GATEWAY_CONNECTOR,
        "gateway_mode_change": APIM_GATEWAY_CONNECTOR,
        # PRP-112: a governance model allow-list on NeuroSphere-owned grant products. Target
        # ``enforcement_binding``; deliberately NOT a TARGET_KIND_CONNECTORS entry, so
        # ``enforcement_mode_change`` on the same entity type keeps reaching platform-control.
        "gateway_policy_apply": APIM_GATEWAY_CONNECTOR,
        # PRP-108: NeuroSphere's own governed state (the platform-control write target). Until
        # that connector is registered as a write target these kinds stay advisory. No
        # TARGET_KIND_CONNECTORS entry: an entity-type override would capture other kinds
        # (PRP-112's gateway_policy_apply on a binding must keep reaching APIM).
        "agent_version_approve": PLATFORM_CONTROL_CONNECTOR,
        "agent_version_suspend": PLATFORM_CONTROL_CONNECTOR,
        "capture_policy_change": PLATFORM_CONTROL_CONNECTOR,
        "governance_policy_publish": PLATFORM_CONTROL_CONNECTOR,
        "enforcement_mode_change": PLATFORM_CONTROL_CONNECTOR,
        # PRP-121: target entity type ``unity_lineage`` (default) or ``purview_lineage``.
        "lineage_push": UNITY_LINEAGE_CONNECTOR,
        # PRP-133: an incident handed to GitHub Issues (target entity type ``incident``).
        # Registered only when NS_TICKETS_GITHUB_* is configured; otherwise advisory.
        "ticket_create": GITHUB_ISSUES_CONNECTOR,
    }
)

#: target entity_type -> connector manifest name, overriding ACTION_CONNECTORS for that target.
TARGET_KIND_CONNECTORS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "apim_backend": APIM_GATEWAY_CONNECTOR,
        "grant": APIM_GATEWAY_CONNECTOR,
        # PRP-121: used by no kind but lineage_push.
        "purview_lineage": PURVIEW_LINEAGE_CONNECTOR,
    }
)


@runtime_checkable
class WriteTargetSource[T](Protocol):
    """Registry of connectors accepted as action targets, keyed by manifest name."""

    def supports(self, name: str, action: str) -> bool:
        """True when ``name`` is registered and its manifest declares ``action``."""
        ...

    def get(self, name: str) -> T:
        """The registered connector; raises when ``name`` is not registered."""
        ...


@runtime_checkable
class KeyedWriteTargetSource[T](Protocol):
    """A :class:`WriteTargetSource` that also selects by ``target_key`` (the intent's domain id,
    PRP-54); ``WriteTargetRegistry`` is one. Only consulted when a key is given."""

    def supports(self, name: str, action: str, *, target_key: str | None = None) -> bool: ...

    def get(self, name: str, *, target_key: str | None = None) -> T: ...


def connector_name_for(action_kind: str, target_kind: str | None = None) -> str | None:
    """Manifest name of the connector for ``action_kind`` on ``target_kind``, or ``None``.

    Without ``target_kind`` this is the kind's default connector.
    """
    default = ACTION_CONNECTORS.get(action_kind)
    if default is None:
        return None
    if target_kind is not None:
        return TARGET_KIND_CONNECTORS.get(target_kind, default)
    return default


def connector_names_for(action_kind: str) -> tuple[str, ...]:
    """Every connector that may execute ``action_kind`` (default first, then overrides)."""
    default = ACTION_CONNECTORS.get(action_kind)
    if default is None:
        return ()
    extra = sorted(
        name
        for name in set(TARGET_KIND_CONNECTORS.values()) - {default}
        if _OVERRIDE_ONLY_FOR.get(name, action_kind) == action_kind
    )
    return (default, *extra)


#: Override connectors that serve one kind only (PRP-121): never listed as a candidate for others.
_OVERRIDE_ONLY_FOR: Final[Mapping[str, str]] = MappingProxyType(
    {PURVIEW_LINEAGE_CONNECTOR: "lineage_push"}
)


def resolve_write_target[T](
    source: WriteTargetSource[T],
    action_kind: str,
    target_kind: str | None = None,
    *,
    target_key: str | None = None,
) -> T | None:
    """The write connector for ``action_kind`` (on ``target_kind``), or ``None`` (advisory).

    ``supports`` is asked first, so ``get`` is only called for a registered connector that
    declares the action; an unexpected ``get`` failure propagates (it is not "advisory").
    """
    name = connector_name_for(action_kind, target_kind)
    if name is None:
        return None
    return _resolve_named(source, name, action_kind, target_key)


def _resolve_named[T](
    source: WriteTargetSource[T], name: str, action_kind: str, target_key: str | None
) -> T | None:
    if target_key is None:
        # Call shape unchanged for sources that predate the key (PRP-54).
        return source.get(name) if source.supports(name, action_kind) else None
    keyed = cast("KeyedWriteTargetSource[T]", source)
    if not keyed.supports(name, action_kind, target_key=target_key):
        return None
    return keyed.get(name, target_key=target_key)


def resolve_write_targets[T](
    source: WriteTargetSource[T], action_kind: str, *, target_key: str | None = None
) -> dict[str, T]:
    """Every registered connector that declares ``action_kind``, by manifest name."""
    found: dict[str, T] = {}
    for name in connector_names_for(action_kind):
        target = _resolve_named(source, name, action_kind, target_key)
        if target is not None:
            found[name] = target
    return found
