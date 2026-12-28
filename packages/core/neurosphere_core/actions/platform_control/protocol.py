"""The platform-control handler protocol and its value types (PRP-108 item 1).

A platform-control handler changes NeuroSphere's OWN governed state (a policy version, an
enforcement binding, a capture policy, an agent version's approval block) for one or more action
kinds. It is pure core: no connector SDK, no service import. The worker's ``platform-control``
write connector (item 3) adapts these calls to ``WriteConnector`` and audits apply and rollback;
the executor never calls a handler directly.

The calls mirror the write path:

* :meth:`PlatformControlHandler.current_version` - the target's ETag in its store;
* :meth:`PlatformControlHandler.plan` - the dry run: the diff grammar must belong to the kind
  (``action_kind_mismatch``), the target must be in the deployment's cloud
  (``cloud_boundary_mismatch``) and the version the intent was confirmed against must still be
  current (``stale_version`` reason ``target_version_changed``); nothing is written and the
  evidence carries ``effect: neurosphere_state``;
* :meth:`PlatformControlHandler.apply` - the write through the store or repository with the
  caller's server-derived scope, stamping the contract's evidence fields;
* :meth:`PlatformControlHandler.read_back` - reads the STORE again (never the apply result) and
  checks every field the diff names;
* :meth:`PlatformControlHandler.rollback` - restores the prior value named by the rollback
  token (a bounded token; a prior record too large for it lives in a
  :class:`~neurosphere_core.actions.platform_control.snapshots.PriorStateStore`); a second
  call (or a target a later change already moved) is ``not_needed``.

Refusals are a closed set of reason codes (:data:`PLATFORM_CONTROL_REASONS`) on the shipped
error taxonomy; a store's own reason (for example ``policy_modified``) passes through unchanged.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Literal, Protocol, runtime_checkable

from neurosphere_contracts.actions.v1.action_intent import ProposedDiff
from neurosphere_contracts.actions.v1.target_ref import TargetRef

from neurosphere_core.actions.errors import TARGET_VERSION_CHANGED
from neurosphere_core.scope import IdentityScope

__all__ = [
    "ACTION_KIND_MISMATCH",
    "APPROVAL_UNCHANGED",
    "CLOUD_BOUNDARY_MISMATCH",
    "EFFECT_NEUROSPHERE_STATE",
    "EVIDENCE_REQUIRED",
    "INVALID_SNAPSHOT_KEY",
    "INVALID_TARGET_ID",
    "PLATFORM_CONTROL_REASONS",
    "POINT_CANNOT_ENFORCE",
    "PRIOR_STATE_CONFLICT",
    "ROLLBACK_TOKEN_INVALID",
    "ROLLBACK_TOKEN_MAX_CHARS",
    "ROLLBACK_TOKEN_TOO_LARGE",
    "ROLLBACK_UNAVAILABLE",
    "TARGET_DOMAIN_MISMATCH",
    "TARGET_NOT_FOUND",
    "TARGET_VERSION_CHANGED",
    "AppliedChange",
    "PlannedChange",
    "PlatformControlContext",
    "PlatformControlHandler",
    "PlatformControlRequest",
    "ReadBack",
    "ReadBackCheck",
    "RollbackOutcome",
]

#: The ``effect`` every handler's evidence names: NeuroSphere's own state, never an external one.
EFFECT_NEUROSPHERE_STATE: Final = "neurosphere_state"

#: The diff grammar, target entity type or rollback token belongs to another action kind.
ACTION_KIND_MISMATCH: Final = "action_kind_mismatch"
#: The target's canonical id names another cloud than this deployment's.
CLOUD_BOUNDARY_MISMATCH: Final = "cloud_boundary_mismatch"
#: ``enforce`` on an enforcement point that cannot block in this deployment's cloud.
POINT_CANNOT_ENFORCE: Final = "point_cannot_enforce"
#: The target is missing or outside the caller's scope (indistinguishable).
TARGET_NOT_FOUND: Final = "platform_target_not_found"
#: The target canonical id does not fit ``<cloud>:<customer>:neurosphere:<type>:<id>``.
INVALID_TARGET_ID: Final = "invalid_target_id"
#: Apply needs the executed intent's id and the approving audit id.
EVIDENCE_REQUIRED: Final = "intent_evidence_required"
#: The change would leave the approval block as it is.
APPROVAL_UNCHANGED: Final = "approval_unchanged"
#: The rollback token is not one this handler wrote.
ROLLBACK_TOKEN_INVALID: Final = "rollback_token_invalid"  # noqa: S105 - a reason code
#: The stored state cannot be put back with the shipped interfaces (for example a retire).
ROLLBACK_UNAVAILABLE: Final = "rollback_unavailable"
#: A built rollback token is longer than the executor can persist (a handler bug, never input).
ROLLBACK_TOKEN_TOO_LARGE: Final = "rollback_token_too_large"  # noqa: S105 - a reason code
#: A different prior-state snapshot is already recorded for this intent.
PRIOR_STATE_CONFLICT: Final = "prior_state_conflict"
#: A snapshot key is empty, too long or holds a character a document id cannot hold.
INVALID_SNAPSHOT_KEY: Final = "invalid_snapshot_key"

#: ``ApplyResult.rollback_token`` is capped at this many characters (connector SDK write models).
ROLLBACK_TOKEN_MAX_CHARS: Final = 1024

#: The target lives in another domain than the executed intent.
TARGET_DOMAIN_MISMATCH: Final = "target_domain_mismatch"

#: Every reason a platform-control handler raises itself (store reasons pass through).
PLATFORM_CONTROL_REASONS: Final = frozenset(
    {
        ACTION_KIND_MISMATCH,
        CLOUD_BOUNDARY_MISMATCH,
        POINT_CANNOT_ENFORCE,
        TARGET_NOT_FOUND,
        INVALID_TARGET_ID,
        EVIDENCE_REQUIRED,
        APPROVAL_UNCHANGED,
        ROLLBACK_TOKEN_INVALID,
        ROLLBACK_UNAVAILABLE,
        ROLLBACK_TOKEN_TOO_LARGE,
        PRIOR_STATE_CONFLICT,
        INVALID_SNAPSHOT_KEY,
        TARGET_DOMAIN_MISMATCH,
        TARGET_VERSION_CHANGED,
    }
)

EvidenceValue = str | int | bool | None


@dataclass(frozen=True, slots=True)
class PlatformControlContext:
    """Who changes the state, and the executed intent's ids (never trusted from the diff).

    ``scope`` is the SERVER-DERIVED scope of the writer (the worker's); handlers never widen it.
    ``intent_id`` is the executed intent and ``audit_id`` the audit record of the approval that
    authorizes it (both lowercase UUIDs; required by :meth:`PlatformControlHandler.apply`).
    ``decided_by`` is the approver's person canonical id stamped on an agent version's approval
    block (``None`` when the caller does not know it). ``domain_id`` is the executed intent's
    domain: a rollback refuses a target that lives in another one, even inside the scope.
    """

    scope: IdentityScope
    correlation_id: str
    intent_id: str | None = None
    audit_id: str | None = None
    decided_by: str | None = None
    domain_id: str | None = None


@dataclass(frozen=True, slots=True)
class PlatformControlRequest:
    """The intent's exact action kind, target, target version and diff."""

    action_kind: str
    target: TargetRef
    target_version: str
    proposed_diff: ProposedDiff


@dataclass(frozen=True, slots=True)
class PlannedChange:
    """The dry run: nothing was written. ``evidence`` holds ids, versions and reason codes only."""

    target: TargetRef
    target_version: str
    planned_diff: ProposedDiff
    would_change: bool
    evidence: Mapping[str, EvidenceValue]


@dataclass(frozen=True, slots=True)
class AppliedChange:
    """A real write happened. ``rollback_token`` is what :meth:`~PlatformControlHandler.rollback`
    needs to restore the prior value: ids, versions and a snapshot key, never content, and at most
    :data:`ROLLBACK_TOKEN_MAX_CHARS` characters."""

    target: TargetRef
    version_before: str
    version_after: str | None
    applied_diff: ProposedDiff
    rollback_token: str
    evidence: Mapping[str, EvidenceValue]


@dataclass(frozen=True, slots=True)
class ReadBackCheck:
    """One field the diff names, compared with the value read from the store."""

    op: str
    path: str
    expected: Any
    observed: Any
    matched: bool


@dataclass(frozen=True, slots=True)
class ReadBack:
    """What the store holds now; ``matched`` only when every check matched."""

    target: TargetRef
    observed_state: Mapping[str, Any]
    observed_version: str | None
    checks: tuple[ReadBackCheck, ...] = field(default=())

    @property
    def matched(self) -> bool:
        return bool(self.checks) and all(c.matched for c in self.checks)

    @property
    def mismatched_paths(self) -> tuple[str, ...]:
        return tuple(c.path for c in self.checks if not c.matched)


@dataclass(frozen=True, slots=True)
class RollbackOutcome:
    """``rolled_back`` after a restore; ``not_needed`` when the target no longer holds the
    applied change (already rolled back, or superseded by a later change)."""

    target: TargetRef
    status: Literal["rolled_back", "not_needed"]
    version_after: str | None = None


@runtime_checkable
class PlatformControlHandler(Protocol):
    """One handler per family of NeuroSphere-internal governed state (module docstring)."""

    @property
    def entity_types(self) -> frozenset[str]:
        """Target entity types this handler changes."""
        ...

    @property
    def action_kinds(self) -> frozenset[str]:
        """Action kinds this handler executes."""
        ...

    async def current_version(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> str | None:
        """The target's current ETag in its store; ``None`` only when the change creates the
        record (a capture policy ``propose`` of a new policy). ``not_found`` when it is absent
        (and the change does not create it) or outside the scope."""
        ...

    async def plan(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> PlannedChange:
        """Validate grammar, cloud, scope and version; write nothing."""
        ...

    async def apply(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> AppliedChange:
        """Plan again, then write through the store under ``ctx.scope``."""
        ...

    async def read_back(
        self, ctx: PlatformControlContext, request: PlatformControlRequest
    ) -> ReadBack:
        """Read the store and check every field the diff names."""
        ...

    async def rollback(
        self, ctx: PlatformControlContext, target: TargetRef, rollback_token: str
    ) -> RollbackOutcome:
        """Restore the prior value captured at apply; idempotent."""
        ...
