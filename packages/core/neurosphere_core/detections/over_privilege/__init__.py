"""Over-privilege findings (PRP-119): ``unused_entitlement`` and ``excess_write_entitlement``.

Advisory rule findings over PRP-118 entitlements. Nothing here blocks, revokes or proposes
changing an entitlement.
"""

from neurosphere_core.detections.over_privilege.readers import (
    KIND_EXCESS_WRITE_ENTITLEMENT,
    KIND_UNUSED_ENTITLEMENT,
    REASON_ENTITLEMENT_NOT_COLLECTED,
    REASON_NO_ACTIVITY_EVIDENCE,
    REASON_USAGE_SIGNAL_UNAVAILABLE,
    RULE_EXCESS_WRITE_ENTITLEMENT,
    RULE_UNUSED_ENTITLEMENT,
    EntitlementUse,
    EntitlementUseRead,
    EntitlementUseReader,
    OverPrivilegeResult,
    UsageSignal,
)
from neurosphere_core.detections.over_privilege.rules import (
    DEFAULT_WINDOW_DAYS,
    ExcessWriteEntitlementRule,
    UnusedEntitlementRule,
)

__all__ = [
    "DEFAULT_WINDOW_DAYS",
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
    "ExcessWriteEntitlementRule",
    "OverPrivilegeResult",
    "UnusedEntitlementRule",
    "UsageSignal",
]
