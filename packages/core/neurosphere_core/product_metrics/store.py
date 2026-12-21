"""Usage store port and the in-memory twin (PRP-134 item 3).

Two document kinds, both in the ``product_usage`` container, partitioned by customer, each with a
per-document TTL (``NS_METRICS_USAGE_TTL_DAYS``, default 120):

``active_user``
    ``id`` = the week digest (``digest.week_digest``), ``week``. One document per person per week,
    however many turns. No principal id, name, conversation id or text.
``turn``
    ``id`` = a random per-turn id, ``week``, ``outcome`` (``done``, ``abstain``, ``denied``,
    ``error``) and ``latency_ms``. Nothing links it to a person or a conversation.

Reads return counts and summaries only; no method lists documents or digests.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, Protocol, runtime_checkable

__all__ = [
    "ACTIVE_USER",
    "DEFAULT_TTL_DAYS",
    "MAX_TURNS_PER_WEEK",
    "OUTCOMES",
    "TURN",
    "InMemoryUsageStore",
    "Outcome",
    "TurnStats",
    "UsageStore",
    "percentile",
    "summarise_turns",
]

ACTIVE_USER: Final = "active_user"
TURN: Final = "turn"
DEFAULT_TTL_DAYS: Final = 120
MAX_TURNS_PER_WEEK: Final = 50_000
"""Scan bound per week; past it the stats are flagged ``truncated``."""

Outcome = Literal["done", "abstain", "denied", "error"]
OUTCOMES: Final[tuple[Outcome, ...]] = ("done", "abstain", "denied", "error")


@dataclass(frozen=True, slots=True)
class TurnStats:
    """Latency summary of one week's turns. Percentiles are ``None`` with no samples."""

    sample_count: int
    median_ms: int | None
    p95_ms: int | None
    outcomes: dict[str, int] = field(default_factory=dict)
    truncated: bool = False


def percentile(sorted_values: Sequence[int], pct: int) -> int | None:
    """Nearest-rank percentile of an ascending sequence; ``None`` when empty."""
    if not sorted_values:
        return None
    rank = max(1, math.ceil(pct / 100 * len(sorted_values)))
    return sorted_values[rank - 1]


def summarise_turns(rows: Iterable[tuple[str, int]], *, truncated: bool = False) -> TurnStats:
    """``rows`` are ``(outcome, latency_ms)`` pairs."""
    pairs = list(rows)
    latencies = sorted(latency for _, latency in pairs)
    outcomes = Counter(outcome for outcome, _ in pairs)
    return TurnStats(
        sample_count=len(pairs),
        median_ms=percentile(latencies, 50),
        p95_ms=percentile(latencies, 95),
        outcomes={k: outcomes[k] for k in OUTCOMES if outcomes.get(k)},
        truncated=truncated,
    )


@runtime_checkable
class UsageStore(Protocol):
    async def record_active_user(
        self, customer_id: str, week: str, digest: str, *, ttl_seconds: int
    ) -> bool:
        """Create the week's active-user document. ``True`` when created, ``False`` when it
        already existed (idempotent: many turns, one document)."""
        raise NotImplementedError

    async def record_turn(
        self,
        customer_id: str,
        week: str,
        turn_id: str,
        outcome: Outcome,
        latency_ms: int,
        *,
        ttl_seconds: int,
    ) -> bool:
        """Create the turn document, create-only on ``turn_id`` (a repeat is ignored)."""
        raise NotImplementedError

    async def distinct_users(self, customer_id: str, week: str) -> int:
        raise NotImplementedError

    async def turn_stats(self, customer_id: str, week: str) -> TurnStats:
        raise NotImplementedError


class InMemoryUsageStore:
    """Twin of ``CosmosUsageStore``. ``documents()`` is for tests that grep for leaks."""

    def __init__(self) -> None:
        self._docs: dict[tuple[str, str], dict[str, Any]] = {}
        self.fail: Exception | None = None
        self.delay_seconds: float = 0.0

    async def _gate(self) -> None:
        if self.delay_seconds:
            import asyncio

            await asyncio.sleep(self.delay_seconds)
        failure = self.fail
        if isinstance(failure, Exception):
            raise failure

    async def record_active_user(
        self, customer_id: str, week: str, digest: str, *, ttl_seconds: int
    ) -> bool:
        await self._gate()
        key = (customer_id, digest)
        if key in self._docs:
            return False
        self._docs[key] = {
            "id": digest,
            "customer_id": customer_id,
            "doc_type": ACTIVE_USER,
            "week": week,
            "ttl": ttl_seconds,
        }
        return True

    async def record_turn(
        self,
        customer_id: str,
        week: str,
        turn_id: str,
        outcome: Outcome,
        latency_ms: int,
        *,
        ttl_seconds: int,
    ) -> bool:
        await self._gate()
        key = (customer_id, turn_id)
        if key in self._docs:
            return False
        self._docs[key] = {
            "id": turn_id,
            "customer_id": customer_id,
            "doc_type": TURN,
            "week": week,
            "outcome": outcome,
            "latency_ms": latency_ms,
            "ttl": ttl_seconds,
        }
        return True

    async def distinct_users(self, customer_id: str, week: str) -> int:
        await self._gate()
        return sum(
            1
            for d in self._docs.values()
            if d["customer_id"] == customer_id
            and d["doc_type"] == ACTIVE_USER
            and d["week"] == week
        )

    async def turn_stats(self, customer_id: str, week: str) -> TurnStats:
        await self._gate()
        rows = [
            (d["outcome"], d["latency_ms"])
            for d in self._docs.values()
            if d["customer_id"] == customer_id and d["doc_type"] == TURN and d["week"] == week
        ]
        return summarise_turns(rows[:MAX_TURNS_PER_WEEK], truncated=len(rows) > MAX_TURNS_PER_WEEK)

    def documents(self) -> list[dict[str, Any]]:
        return [dict(d) for d in self._docs.values()]
