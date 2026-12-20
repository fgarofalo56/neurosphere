"""Anomaly-recommendation source (the ``recommendations`` container, read only).

Clarification 3: the shipped recommendation store lists by an ``IdentityScope``, which a worker
does not have, so this adapter reads the container directly through :class:`RecommendationRows`:
one bounded, parameterized query inside the rule's ``/customer_id`` + ``/domain_id`` partition
that PROJECTS only the id fields (``recommendation_id``, ``cloud``, ``customer_id``,
``domain_id``, ``kind``, ``subject_ids``, ``created_at``). Rationale, estimates and every other
field are never read.

Kinds: ``cost_spike``, ``latency_degradation`` and ``error_rate_degradation`` (the anomaly
kinds), narrowed by the rule's ``recommendation_kinds``. One signal per recommendation created
inside the window: subject its first subject id, evidence the recommendation id, severity
``medium`` (the rule's own severity still applies to the incident).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Final, Protocol, runtime_checkable

from neurosphere_core.incidents.models import ANOMALY_KINDS, AlertRule, format_ts, parse_ts
from neurosphere_core.incidents.sources.base import (
    MAX_SIGNALS_PER_RULE,
    SourceRead,
    make_signal,
)

__all__ = [
    "CosmosRecommendationRows",
    "InMemoryRecommendationRows",
    "RecommendationRows",
    "RecommendationSource",
]

_SEVERITY: Final = "medium"
_FIELDS: Final = (
    "recommendation_id",
    "cloud",
    "customer_id",
    "domain_id",
    "kind",
    "subject_ids",
    "created_at",
)


@runtime_checkable
class RecommendationRows(Protocol):
    async def recent(
        self,
        customer_id: str,
        domain_id: str,
        kinds: Sequence[str],
        since: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Projected rows (the id fields only) created at or after ``since``, newest first."""
        ...


class CosmosRecommendationRows:
    """:class:`RecommendationRows` over the aio ``recommendations`` container (read only)."""

    def __init__(self, container: Any) -> None:
        self._container = container

    async def recent(
        self,
        customer_id: str,
        domain_id: str,
        kinds: Sequence[str],
        since: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        params: list[dict[str, Any]] = [
            {"name": "@limit", "value": max(1, min(limit, MAX_SIGNALS_PER_RULE))},
            {"name": "@since", "value": since},
            {"name": "@doc_type", "value": "recommendation"},
        ]
        names: list[str] = []
        for index, kind in enumerate(list(kinds)[:16]):
            names.append(f"@k{index}")
            params.append({"name": f"@k{index}", "value": kind})
        if not names:
            return []
        projection = ", ".join(f"c.{f}" for f in _FIELDS)
        sql = (
            f"SELECT TOP @limit {projection} FROM c WHERE c.doc_type = @doc_type "  # noqa: S608 - fixed field names, values are parameters
            f"AND c.kind IN ({', '.join(names)}) AND c.created_at >= @since "
            "ORDER BY c.created_at DESC"
        )
        return [
            dict(row)
            async for row in self._container.query_items(
                sql, parameters=params, partition_key=[customer_id, domain_id]
            )
        ]


class InMemoryRecommendationRows:
    """Test double holding full recommendation documents; returns the projection only."""

    def __init__(self, documents: Sequence[Mapping[str, Any]] = ()) -> None:
        self.documents = [dict(d) for d in documents]

    async def recent(
        self,
        customer_id: str,
        domain_id: str,
        kinds: Sequence[str],
        since: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        rows = [
            {f: d.get(f) for f in _FIELDS}
            for d in self.documents
            if d.get("customer_id") == customer_id
            and d.get("domain_id") == domain_id
            and d.get("kind") in kinds
            and str(d.get("created_at", "")) >= since
        ]
        rows.sort(key=lambda r: str(r.get("created_at")), reverse=True)
        return rows[:limit]


class RecommendationSource:
    @property
    def source(self) -> str:
        return "recommendation"

    def __init__(self, rows: RecommendationRows) -> None:
        self._rows = rows

    async def read(self, rule: AlertRule, now: datetime, state: Mapping[str, Any]) -> SourceRead:
        result = SourceRead()
        wanted = {k.root for k in rule.conditions.recommendation_kinds or []}
        kinds = sorted(ANOMALY_KINDS & wanted if wanted else ANOMALY_KINDS)
        if not kinds:
            return result
        since = format_ts(now - timedelta(minutes=rule.conditions.window_minutes))
        rows = await self._rows.recent(
            rule.customer_id.root, rule.domain_id.root, kinds, since, MAX_SIGNALS_PER_RULE
        )
        for row in rows:
            rec_id = row.get("recommendation_id")
            subjects = row.get("subject_ids")
            created = row.get("created_at")
            if (
                not isinstance(rec_id, str)
                or not isinstance(subjects, list)
                or not subjects
                or not isinstance(created, str)
                or row.get("kind") not in kinds
            ):
                result.dropped += 1
                continue
            try:
                observed = parse_ts(created)
            except ValueError:
                result.dropped += 1
                continue
            subject_list: list[object] = list(subjects)  # pyright: ignore[reportUnknownArgumentType]
            signal = make_signal(
                rule,
                cloud=row.get("cloud"),
                customer_id=row.get("customer_id"),
                domain_id=row.get("domain_id"),
                subject_id=subject_list[0],
                severity=_SEVERITY,
                observed_at=observed,
                dedup_key=f"recommendation:{rec_id}" if len(rec_id) <= 280 else "invalid key",
                evidence=[("recommendation", rec_id)],
                affected=subject_list,
            )
            if signal is None:
                result.dropped += 1
                continue
            result.signals.append(signal)
        result.truncated = len(rows) >= MAX_SIGNALS_PER_RULE
        return result
