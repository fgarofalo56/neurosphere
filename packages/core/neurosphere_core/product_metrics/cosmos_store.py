"""Cosmos NoSQL :class:`~neurosphere_core.product_metrics.store.UsageStore` (PRP-134 item 3).

Container ``product_usage`` (declared by PRP-131 in ``neurosphere_core.stores.containers``; this
module never creates it): partition key ``/customer_id``, per-document TTL (container default
``-1``, each document carries its own ``ttl`` in seconds). Creates are create-only: a 409 means the
document already exists and is reported as "not created" (an idempotent repeat). Queries are
parameterized and run inside one partition. Outages become ``dependency_transient``
``usage_store_unavailable``; 429 becomes ``rate_limited``. Messages never echo SDK text or
documents.
"""

from __future__ import annotations

from typing import Any, Final, NoReturn

from azure.cosmos.exceptions import CosmosHttpResponseError, CosmosResourceExistsError

from neurosphere_core.errors import DependencyTransientError, NeuroSphereError, RateLimitedError
from neurosphere_core.product_metrics.store import (
    ACTIVE_USER,
    MAX_TURNS_PER_WEEK,
    TURN,
    Outcome,
    TurnStats,
    summarise_turns,
)

__all__ = [
    "DEFAULT_USAGE_CONTAINER",
    "PARTITION_KEY_PATHS",
    "CosmosUsageStore",
    "usage_store_on_database",
]

DEFAULT_USAGE_CONTAINER: Final = "product_usage"
PARTITION_KEY_PATHS: Final = ("/customer_id",)


def _raise_mapped(exc: Exception) -> NoReturn:
    if isinstance(exc, NeuroSphereError):
        raise exc
    if isinstance(exc, CosmosHttpResponseError) and exc.status_code == 429:
        raise RateLimitedError(1, "usage store throttled the request") from exc
    raise DependencyTransientError(
        "usage store is unavailable", reason="usage_store_unavailable"
    ) from exc


class CosmosUsageStore:
    def __init__(self, container: Any) -> None:
        self._container = container

    async def _create(self, body: dict[str, Any]) -> bool:
        try:
            await self._container.create_item(body=body)
        except CosmosResourceExistsError:
            return False
        except Exception as exc:
            _raise_mapped(exc)
        return True

    async def record_active_user(
        self, customer_id: str, week: str, digest: str, *, ttl_seconds: int
    ) -> bool:
        return await self._create(
            {
                "id": digest,
                "customer_id": customer_id,
                "doc_type": ACTIVE_USER,
                "week": week,
                "ttl": ttl_seconds,
            }
        )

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
        return await self._create(
            {
                "id": turn_id,
                "customer_id": customer_id,
                "doc_type": TURN,
                "week": week,
                "outcome": outcome,
                "latency_ms": latency_ms,
                "ttl": ttl_seconds,
            }
        )

    async def _query(self, sql: str, params: list[dict[str, Any]], customer_id: str) -> list[Any]:
        try:
            return [
                row
                async for row in self._container.query_items(
                    sql, parameters=params, partition_key=customer_id
                )
            ]
        except Exception as exc:
            _raise_mapped(exc)

    async def distinct_users(self, customer_id: str, week: str) -> int:
        rows = await self._query(
            "SELECT VALUE COUNT(1) FROM c WHERE c.doc_type = @doc_type AND c.week = @week",
            [{"name": "@doc_type", "value": ACTIVE_USER}, {"name": "@week", "value": week}],
            customer_id,
        )
        return int(rows[0]) if rows else 0

    async def turn_stats(self, customer_id: str, week: str) -> TurnStats:
        rows = await self._query(
            "SELECT TOP @limit c.outcome, c.latency_ms FROM c "
            "WHERE c.doc_type = @doc_type AND c.week = @week",
            [
                {"name": "@limit", "value": MAX_TURNS_PER_WEEK + 1},
                {"name": "@doc_type", "value": TURN},
                {"name": "@week", "value": week},
            ],
            customer_id,
        )
        pairs = [(str(r["outcome"]), int(r["latency_ms"])) for r in rows]
        return summarise_turns(
            pairs[:MAX_TURNS_PER_WEEK], truncated=len(pairs) > MAX_TURNS_PER_WEEK
        )


def usage_store_on_database(database: Any) -> CosmosUsageStore:
    """The store on an aio ``DatabaseProxy`` (the API builder hands its shared one)."""
    return CosmosUsageStore(database.get_container_client(DEFAULT_USAGE_CONTAINER))
