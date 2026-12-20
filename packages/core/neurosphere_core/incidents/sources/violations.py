"""Policy-violation source (PRP-105 records, read only).

Open violations of the rule's domain whose ``last_seen_at`` is inside the window, optionally
narrowed to the rule's ``policy_ids``. One signal per violation occurrence: the subject is the
violation's subject, the severity is the violation's, the evidence is the violation id. The
dedup key is the violation id plus its occurrence count, so a re-observed violation is one
repeat, and the same observation read twice is none.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any, Final

from neurosphere_core.governance.policy.store import ViolationFilters, ViolationStore
from neurosphere_core.incidents.models import AlertRule, parse_ts
from neurosphere_core.incidents.sources.base import (
    MAX_SIGNALS_PER_RULE,
    SourceRead,
    make_signal,
)
from neurosphere_core.paging import PageRequest

__all__ = ["ViolationSource"]

_PAGE: Final = 200
_MAX_PAGES: Final = 3


class ViolationSource:
    @property
    def source(self) -> str:
        return "policy_violation"

    def __init__(self, store: ViolationStore) -> None:
        self._store = store

    async def read(self, rule: AlertRule, now: datetime, state: Mapping[str, Any]) -> SourceRead:
        result = SourceRead()
        since = now - timedelta(minutes=rule.conditions.window_minutes)
        policies = {p.root for p in rule.conditions.policy_ids or []}
        filters = ViolationFilters(domain_ids=(rule.domain_id.root,), status="open")
        cursor: str | None = None
        for _ in range(_MAX_PAGES):
            page = await self._store.list(
                rule.customer_id.root, filters, PageRequest(page_size=_PAGE, cursor=cursor)
            )
            for stored in page.items:
                v = stored.violation
                if policies and v.policy_id.root not in policies:
                    continue
                seen = parse_ts(v.last_seen_at.root)
                if seen < since:
                    continue
                signal = make_signal(
                    rule,
                    cloud=v.cloud.root,
                    customer_id=v.customer_id.root,
                    domain_id=v.domain_id.root,
                    subject_id=v.subject.canonical_id,
                    severity=v.severity.root,
                    observed_at=seen,
                    dedup_key=f"violation:{v.violation_id.root}:{v.occurrence_count}",
                    evidence=[("policy_violation", v.violation_id.root)],
                    affected=[v.subject.canonical_id],
                )
                if signal is None:
                    result.dropped += 1
                    continue
                result.signals.append(signal)
                if len(result.signals) >= MAX_SIGNALS_PER_RULE:
                    result.truncated = True
                    return result
            cursor = page.next_cursor
            if cursor is None:
                return result
        result.truncated = True
        return result
