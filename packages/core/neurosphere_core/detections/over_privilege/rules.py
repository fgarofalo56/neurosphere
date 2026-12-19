"""The two over-privilege rules (PRP-119 item 2): ``unused.py`` and ``excess_write.py`` logic.

Both are advisory and rule based. Each says what was observed (an entitlement the evidence does
not show used, or a write entitlement where only reads were seen); neither says the identity is
over-privileged in any absolute sense and neither revokes anything.

A finding needs BOTH sides known: the entitlement (identity collection is ``collected``) and the
usage evidence (the target type has a usage signal and the subject has telemetry in the window).
Everything else is counted by reason and produces nothing: absence of evidence is never a
finding, and a truncated read never turns into a "no over-privilege" statement (it only marks the
result partial).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Final

from neurosphere_core.detections.models import (
    RULE_VERSION,
    CoverageStatus,
    Finding,
    opaque,
)
from neurosphere_core.detections.over_privilege.readers import (
    KIND_EXCESS_WRITE_ENTITLEMENT,
    KIND_UNUSED_ENTITLEMENT,
    REASON_ENTITLEMENT_NOT_COLLECTED,
    REASON_NO_ACTIVITY_EVIDENCE,
    REASON_USAGE_SIGNAL_UNAVAILABLE,
    RULE_EXCESS_WRITE_ENTITLEMENT,
    RULE_UNUSED_ENTITLEMENT,
    EntitlementUse,
    EntitlementUseReader,
    OverPrivilegeResult,
)

__all__ = ["ExcessWriteEntitlementRule", "UnusedEntitlementRule"]

logger = logging.getLogger(__name__)

DEFAULT_WINDOW_DAYS: Final = 30
_MAX_EVIDENCE: Final = 20
_WRITE: Final = frozenset({"write", "admin"})


def _gate(entry: EntitlementUse) -> str | None:
    """The reason an entry cannot yield a finding, or ``None`` when both sides are known."""
    if entry.identity_collection != "collected":
        return REASON_ENTITLEMENT_NOT_COLLECTED
    if entry.usage_signal is None:
        return REASON_USAGE_SIGNAL_UNAVAILABLE
    if not entry.has_activity:
        return REASON_NO_ACTIVITY_EVIDENCE
    return None


def _finding(
    rule_id: str, kind: str, subject_id: str, target_id: str, group: list[EntitlementUse]
) -> Finding:
    first = group[0]
    refs = list(
        dict.fromkeys(
            [
                *(e.entitlement_edge_id for e in group),
                first.identity_id,
                first.runs_as_edge_id,
            ]
        )
    )[:_MAX_EVIDENCE]
    return Finding(
        rule_id=rule_id,
        rule_version=RULE_VERSION,
        kind=kind,
        subject_id=subject_id,
        observed=target_id,
        evidence=tuple(opaque("", ref) for ref in refs),
        coverage="full",
        domain_id=first.domain_id,
    )


class _OverPrivilegeRule:
    rule_id: str
    kind: str

    def __init__(self, reader: EntitlementUseReader, *, window_days: int) -> None:
        self._reader = reader
        self._window_days = window_days

    def _applies(self, group: list[EntitlementUse]) -> bool:
        raise NotImplementedError

    def _eligible(self, entry: EntitlementUse) -> bool:
        return True

    async def evaluate(self) -> OverPrivilegeResult:
        try:
            read = await self._reader.read(self._window_days)
        except Exception:
            return OverPrivilegeResult(self.rule_id, CoverageStatus.UNKNOWN, "read_failed")
        if read.status != "ok":
            return OverPrivilegeResult(
                self.rule_id, CoverageStatus.UNKNOWN, read.reason or "read_failed"
            )
        skipped: dict[str, int] = defaultdict(int)
        groups: dict[tuple[str, str], list[EntitlementUse]] = defaultdict(list)
        for entry in read.entries:
            if not self._eligible(entry):
                continue
            reason = _gate(entry)
            if reason is not None:
                skipped[reason] += 1
                continue
            groups[(entry.subject_id, entry.target_id)].append(entry)
        findings = [
            _finding(self.rule_id, self.kind, subject, target, group)
            for (subject, target), group in sorted(groups.items())
            if self._applies(group)
        ]
        logger.info(
            "over-privilege rule evaluated",
            extra={
                "event": "worker.over_privilege_rule",
                "rule": self.rule_id,
                "findings": len(findings),
                "skipped": dict(skipped),
                "truncated": read.truncated,
            },
        )
        return OverPrivilegeResult(
            self.rule_id,
            CoverageStatus.PARTIAL if read.truncated else CoverageStatus.FULL,
            "scan_truncated" if read.truncated else None,
            tuple(findings),
            truncated=read.truncated,
            skipped_by_reason=dict(skipped),
        )


class UnusedEntitlementRule(_OverPrivilegeRule):
    """An entitlement exists and the window shows no use of the target by the subject."""

    rule_id = RULE_UNUSED_ENTITLEMENT
    kind = KIND_UNUSED_ENTITLEMENT

    def _applies(self, group: list[EntitlementUse]) -> bool:
        return not any(e.used_modes for e in group)


class ExcessWriteEntitlementRule(_OverPrivilegeRule):
    """A write or admin entitlement on a data asset where only reads were observed."""

    rule_id = RULE_EXCESS_WRITE_ENTITLEMENT
    kind = KIND_EXCESS_WRITE_ENTITLEMENT

    def _eligible(self, entry: EntitlementUse) -> bool:
        return entry.access in _WRITE and entry.usage_signal == "reads_writes"

    def _applies(self, group: list[EntitlementUse]) -> bool:
        modes = {m for e in group for m in e.used_modes}
        return "read" in modes and "write" not in modes
