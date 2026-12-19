"""Reader port and value types of the over-privilege rules (PRP-119 item 2).

The rules read one flat list of ``EntitlementUse`` entries through ``EntitlementUseReader``: each
entry joins one entitlement (from PRP-118) with what the catalog and the telemetry show about the
subject's use of the target inside the window. The worker reader builds them from the catalog and
the subject metrics; the rules never touch a store. Ids, names of roles and counts only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final, Literal, Protocol, runtime_checkable

from neurosphere_core.detections.models import ReadStatus, RuleResult

__all__ = [
    "KIND_EXCESS_WRITE_ENTITLEMENT",
    "KIND_UNUSED_ENTITLEMENT",
    "REASON_ENTITLEMENT_NOT_COLLECTED",
    "REASON_NO_ACTIVITY_EVIDENCE",
    "REASON_USAGE_SIGNAL_UNAVAILABLE",
    "RULE_EXCESS_WRITE_ENTITLEMENT",
    "RULE_UNUSED_ENTITLEMENT",
    "EntitlementUse",
    "EntitlementUseRead",
    "EntitlementUseReader",
    "OverPrivilegeResult",
    "UsageSignal",
]

KIND_UNUSED_ENTITLEMENT: Final = "unused_entitlement"
KIND_EXCESS_WRITE_ENTITLEMENT: Final = "excess_write_entitlement"
RULE_UNUSED_ENTITLEMENT: Final = "detect.unused_entitlement"
RULE_EXCESS_WRITE_ENTITLEMENT: Final = "detect.excess_write_entitlement"

REASON_NO_ACTIVITY_EVIDENCE: Final = "no_activity_evidence"
REASON_ENTITLEMENT_NOT_COLLECTED: Final = "entitlement_not_collected"
REASON_USAGE_SIGNAL_UNAVAILABLE: Final = "usage_signal_unavailable"

#: ``reads_writes``: observed ``reads``/``writes`` edges to a grounding source. ``uses_model``:
#: observed ``uses_model`` edges to a model deployment. MCP servers and services have none
#: (``invokes`` does not target them), so they carry ``None``.
UsageSignal = Literal["reads_writes", "uses_model"]


@dataclass(frozen=True, slots=True)
class EntitlementUse:
    """One entitlement of a subject's run-as identity on a target, with the usage evidence."""

    subject_id: str
    subject_type: str
    identity_id: str
    identity_collection: str
    runs_as_edge_id: str
    entitlement_edge_id: str
    target_id: str
    target_type: str
    access: Literal["read", "write", "admin"]
    usage_signal: UsageSignal | None
    #: Observed use of the target by the subject (or its agent) in the window: ``read``,
    #: ``write`` or ``use``. Empty means no observed edge.
    used_modes: frozenset[str] = frozenset()
    #: True when the subject has telemetry in the window. The ONLY basis for "never used".
    has_activity: bool = False
    domain_id: str | None = None


@dataclass(frozen=True, slots=True)
class EntitlementUseRead:
    status: ReadStatus = "ok"
    entries: tuple[EntitlementUse, ...] = field(default=())
    truncated: bool = False
    reason: str | None = None


@runtime_checkable
class EntitlementUseReader(Protocol):
    async def read(self, window_days: int) -> EntitlementUseRead: ...


@dataclass(frozen=True, slots=True)
class OverPrivilegeResult(RuleResult):
    """``RuleResult`` plus how many entries produced no finding, by reason."""

    skipped_by_reason: dict[str, int] = field(default_factory=lambda: {})
