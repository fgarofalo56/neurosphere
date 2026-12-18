"""Tool-call guard read service (PRP-113 item 5): bindings and the decision summary.

Both answers are filtered to ONE domain the caller holds ``govpolicy.read`` in (the router
checks it) and to the caller's cloud and customer. The summary reads the guard's in-process
recent decisions; an entry counts in a domain only when a binding of that domain applied to it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Final

from neurosphere_core.governance.enforcement.tools import ToolGuardCounters
from neurosphere_core.governance.policy import (
    ENFORCEMENT_POINT_CAPABILITIES,
    BindingStore,
    StoredBinding,
)
from neurosphere_core.scope import IdentityScope

from neurosphere_api.governance.enforcement.tools.models import (
    EffectCounts,
    GuardState,
    ToolBindingList,
    ToolBindingView,
    ToolDecisionCount,
    ToolDecisionSummary,
)
from neurosphere_api.governance.enforcement.tools.state import ToolGuards
from neurosphere_api.governance.policy.models import PointCapabilityView

__all__ = ["GUARD_POINTS", "ToolGuardReadService"]

GUARD_POINTS: Final = ("tool_call", "mcp_server", "mcp_client")
WINDOW: Final = timedelta(hours=24)
_EFFECTS: Final = ("allow", "audit", "deny")


def _iso(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _capability(point: str) -> PointCapabilityView | None:
    capability = ENFORCEMENT_POINT_CAPABILITIES.get(point)  # pyright: ignore[reportArgumentType]
    if capability is None:
        return None
    return PointCapabilityView(
        point=point,
        can_block=capability.can_block,
        what_it_blocks=capability.what_it_blocks,
        owning_prp=capability.owning_prp,
    )


class ToolGuardReadService:
    def __init__(
        self,
        bindings: BindingStore,
        guards: ToolGuards | None,
        clock: Callable[[], datetime],
    ) -> None:
        self._bindings = bindings
        self._guards = guards
        self._clock = clock

    @property
    def guard_state(self) -> GuardState:
        return "active" if self._guards is not None else "disabled"

    def _entries(self, scope: IdentityScope, domain: str) -> list[tuple[str, str, str]]:
        counters = self._guards.counters if self._guards is not None else None
        if not isinstance(counters, ToolGuardCounters):
            return []
        since = self._clock() - WINDOW
        return [
            (str(e.point), e.tool, str(e.effect))
            for e in counters.entries_since(since)
            if e.cloud == scope.cloud
            and e.customer_id == scope.customer_id
            and domain in e.domain_ids
        ]

    async def list_bindings(self, scope: IdentityScope, domain: str) -> ToolBindingList:
        stored: list[StoredBinding] = []
        for point in GUARD_POINTS:
            found = await self._bindings.list(scope.customer_id, point=point, domain_ids=(domain,))
            stored.extend(found)
        mine = [
            s
            for s in stored
            if s.binding.cloud.root == scope.cloud and s.binding.domain_id.root == domain
        ]
        per_point: dict[str, Counter[str]] = {p: Counter() for p in GUARD_POINTS}
        for point, _tool, effect in self._entries(scope, domain):
            per_point.setdefault(point, Counter())[effect] += 1
        items = [
            ToolBindingView(
                binding=s.binding.model_dump(mode="json"),
                etag=s.etag,
                version=s.version,
                retired=s.retired,
                capability=_capability(s.binding.point.root),
                last_24h=EffectCounts(**{e: per_point[s.binding.point.root][e] for e in _EFFECTS}),
            )
            for s in mine
        ]
        return ToolBindingList(guard_state=self.guard_state, items=items)

    def summary(self, scope: IdentityScope, domain: str) -> ToolDecisionSummary:
        now = self._clock()
        counts = Counter(self._entries(scope, domain))
        items = [
            ToolDecisionCount(point=p, tool=t, effect=e, count=n)  # pyright: ignore[reportArgumentType]
            for (p, t, e), n in sorted(counts.items())
        ]
        return ToolDecisionSummary(
            domain_id=domain,
            since=_iso(now - WINDOW),
            until=_iso(now),
            guard_state=self.guard_state,
            items=items,
        )
