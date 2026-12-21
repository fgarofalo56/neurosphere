"""Read side of the safety records, for PRP-129 (CI gate), PRP-108 (approval) and the cards.

Always called with the caller's own :class:`IdentityScope`: a record is visible only in a domain
where the scope holds ``data.read`` at execution time (the same rule as the evaluation results it
sits beside). A subject with no visible record and a subject whose records are all out of scope
answer the same way (``None`` plus ``no_safety_record``), so the reader never reveals that a
record exists somewhere the caller cannot see. This module never writes and never decides
anything: it does not say whether a record is enough for anything.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord

from neurosphere_core.auth.scope.permissions import Permission, domains_with_permission, permits
from neurosphere_core.evaluation.safety.store import MAX_LIST, SafetyEvaluationStore
from neurosphere_core.scope import IdentityScope

__all__ = [
    "NO_SAFETY_RECORD",
    "LatestSafetyRecord",
    "SafetyEvaluationReader",
    "SafetyRecordList",
]

NO_SAFETY_RECORD: Final = "no_safety_record"
PermissionCheck = Callable[[IdentityScope, Permission, str, datetime], bool]
Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _check(scope: IdentityScope, permission: Permission, domain_id: str, now: datetime) -> bool:
    return permits(scope, permission, now=now, domain_id=domain_id)


@dataclass(frozen=True, slots=True)
class LatestSafetyRecord:
    """The newest record, or ``None`` with a reason code when the caller can see none."""

    record: SafetyEvaluationRecord | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class SafetyRecordList:
    items: tuple[SafetyEvaluationRecord, ...]
    truncated: bool


class SafetyEvaluationReader:
    def __init__(
        self,
        store: SafetyEvaluationStore,
        *,
        permission_check: PermissionCheck = _check,
        clock: Clock = _utc_now,
    ) -> None:
        self._store = store
        self._check = permission_check
        self._clock = clock

    def _readable(self, scope: IdentityScope, domain_id: str | None) -> list[str]:
        now = self._clock()
        if domain_id is not None:
            return [domain_id] if self._check(scope, Permission.DATA_READ, domain_id, now) else []
        prefix = f"{scope.cloud}:{scope.customer_id}:"
        return sorted(
            d
            for d in domains_with_permission(scope, Permission.DATA_READ, now=now)
            if d.startswith(prefix) and self._check(scope, Permission.DATA_READ, d, now)
        )

    async def list_for(
        self,
        scope: IdentityScope,
        subject_id: str,
        *,
        limit: int = 50,
        domain_id: str | None = None,
    ) -> SafetyRecordList:
        """Newest first across the readable domains (or the one named), at most ``limit``."""
        size = max(1, min(limit, MAX_LIST))
        found: list[SafetyEvaluationRecord] = []
        for domain in self._readable(scope, domain_id):
            rows = await self._store.list_for_subject(
                scope.customer_id, domain, subject_id, limit=size + 1
            )
            found.extend(r.record for r in rows if r.record.cloud.root == scope.cloud)
        found.sort(key=lambda r: (_key(r), r.record_id.root), reverse=True)
        return SafetyRecordList(tuple(found[:size]), len(found) > size)

    async def latest_for(
        self, scope: IdentityScope, subject_id: str, *, domain_id: str | None = None
    ) -> LatestSafetyRecord:
        """The newest record by ``performed_at`` (``None`` plus ``no_safety_record`` otherwise)."""
        listed = await self.list_for(scope, subject_id, limit=1, domain_id=domain_id)
        if not listed.items:
            return LatestSafetyRecord(None, NO_SAFETY_RECORD)
        return LatestSafetyRecord(listed.items[0], None)


def _key(record: SafetyEvaluationRecord) -> datetime:
    return datetime.fromisoformat(record.performed_at.root.replace("Z", "+00:00"))
