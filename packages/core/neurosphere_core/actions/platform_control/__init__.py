"""Platform-control handlers: NeuroSphere's own governed state as action targets (PRP-108).

Pure core (no connector SDK, no services). Each handler plans, applies, reads back and rolls
back one family of NeuroSphere-internal state through its shipped store; the worker's
``platform-control`` write connector adapts them to the executor and audits apply and rollback.
Every result names the effect ``neurosphere_state`` (:data:`EFFECT_NEUROSPHERE_STATE`): the
governed state is the target, never a stand-in for an external change.

* :mod:`.protocol` - :class:`PlatformControlHandler`, the value types and the closed reasons;
* :mod:`.registry` - :class:`PlatformControlHandlers` (one handler per action kind);
* :mod:`.snapshots` - :class:`PriorStateStore`, where a handler keeps the prior state its
  rollback restores, so a rollback token stays within :data:`ROLLBACK_TOKEN_MAX_CHARS`;
* :mod:`.cosmos_snapshots` - :class:`CosmosPriorStateStore` over the
  ``platform_control_snapshots`` container (per-item TTL);
* :mod:`.policy_publish` - ``governance_policy_publish`` over :class:`PolicyLifecycle`;
* :mod:`.mode_change` - ``enforcement_mode_change`` over :class:`BindingStore`;
* :mod:`.capture` - ``capture_policy_change`` over PRP-103's governed change function, and its
  diff grammar;
* :mod:`.agent_version` - ``agent_version_approve`` / ``agent_version_suspend`` over the catalog
  repository, and their diff grammar.
"""

from neurosphere_core.actions.platform_control._common import target_domain_mismatch
from neurosphere_core.actions.platform_control.agent_version import (
    AGENT_VERSION_APPROVE_KIND,
    AGENT_VERSION_ENTITY_TYPE,
    AGENT_VERSION_SUSPEND_KIND,
    BAD_AGENT_VERSION_DIFF,
    AgentVersionApproveDiff,
    AgentVersionHandler,
    AgentVersionSuspendDiff,
    agent_version_target,
    agent_version_target_version,
    build_approve_diff,
    build_suspend_diff,
    parse_agent_version_approve_diff,
    parse_agent_version_suspend_diff,
)
from neurosphere_core.actions.platform_control.capture import (
    BAD_CAPTURE_CHANGE_DIFF,
    CAPTURE_POLICY_CHANGE_KIND,
    CAPTURE_STAGE_ALLOWED_FROM,
    CapturePolicyChangeDiff,
    CapturePolicyChangeHandler,
    capture_change_diff,
    capture_change_target,
    capture_change_target_version,
    parse_capture_change_diff,
)
from neurosphere_core.actions.platform_control.cosmos_snapshots import (
    DEFAULT_SNAPSHOT_CONTAINER,
    DEFAULT_SNAPSHOT_TTL_SECONDS,
    SNAPSHOT_PARTITION_KEY_PATH,
    CosmosPriorStateStore,
    create_snapshot_container,
)
from neurosphere_core.actions.platform_control.mode_change import (
    COMMERCIAL_ONLY_POINTS,
    EnforcementModeChangeHandler,
    point_can_enforce,
)
from neurosphere_core.actions.platform_control.policy_publish import (
    GovernancePolicyPublishHandler,
)
from neurosphere_core.actions.platform_control.protocol import (
    ACTION_KIND_MISMATCH,
    APPROVAL_UNCHANGED,
    CLOUD_BOUNDARY_MISMATCH,
    EFFECT_NEUROSPHERE_STATE,
    EVIDENCE_REQUIRED,
    INVALID_SNAPSHOT_KEY,
    INVALID_TARGET_ID,
    PLATFORM_CONTROL_REASONS,
    POINT_CANNOT_ENFORCE,
    PRIOR_STATE_CONFLICT,
    ROLLBACK_TOKEN_INVALID,
    ROLLBACK_TOKEN_MAX_CHARS,
    ROLLBACK_TOKEN_TOO_LARGE,
    ROLLBACK_UNAVAILABLE,
    TARGET_DOMAIN_MISMATCH,
    TARGET_NOT_FOUND,
    TARGET_VERSION_CHANGED,
    AppliedChange,
    PlannedChange,
    PlatformControlContext,
    PlatformControlHandler,
    PlatformControlRequest,
    ReadBack,
    ReadBackCheck,
    RollbackOutcome,
)
from neurosphere_core.actions.platform_control.registry import (
    DuplicateHandlerError,
    PlatformControlHandlers,
)
from neurosphere_core.actions.platform_control.snapshots import (
    SNAPSHOT_KEY_MAX_CHARS,
    InMemoryPriorStateStore,
    JSONValue,
    PriorStateStore,
    snapshot_key,
)

__all__ = [
    "ACTION_KIND_MISMATCH",
    "AGENT_VERSION_APPROVE_KIND",
    "AGENT_VERSION_ENTITY_TYPE",
    "AGENT_VERSION_SUSPEND_KIND",
    "APPROVAL_UNCHANGED",
    "BAD_AGENT_VERSION_DIFF",
    "BAD_CAPTURE_CHANGE_DIFF",
    "CAPTURE_POLICY_CHANGE_KIND",
    "CAPTURE_STAGE_ALLOWED_FROM",
    "CLOUD_BOUNDARY_MISMATCH",
    "COMMERCIAL_ONLY_POINTS",
    "DEFAULT_SNAPSHOT_CONTAINER",
    "DEFAULT_SNAPSHOT_TTL_SECONDS",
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
    "SNAPSHOT_KEY_MAX_CHARS",
    "SNAPSHOT_PARTITION_KEY_PATH",
    "TARGET_DOMAIN_MISMATCH",
    "TARGET_NOT_FOUND",
    "TARGET_VERSION_CHANGED",
    "AgentVersionApproveDiff",
    "AgentVersionHandler",
    "AgentVersionSuspendDiff",
    "AppliedChange",
    "CapturePolicyChangeDiff",
    "CapturePolicyChangeHandler",
    "CosmosPriorStateStore",
    "DuplicateHandlerError",
    "EnforcementModeChangeHandler",
    "GovernancePolicyPublishHandler",
    "InMemoryPriorStateStore",
    "JSONValue",
    "PlannedChange",
    "PlatformControlContext",
    "PlatformControlHandler",
    "PlatformControlHandlers",
    "PlatformControlRequest",
    "PriorStateStore",
    "ReadBack",
    "ReadBackCheck",
    "RollbackOutcome",
    "agent_version_target",
    "agent_version_target_version",
    "build_approve_diff",
    "build_suspend_diff",
    "capture_change_diff",
    "capture_change_target",
    "capture_change_target_version",
    "create_snapshot_container",
    "parse_agent_version_approve_diff",
    "parse_agent_version_suspend_diff",
    "parse_capture_change_diff",
    "point_can_enforce",
    "snapshot_key",
    "target_domain_mismatch",
]
