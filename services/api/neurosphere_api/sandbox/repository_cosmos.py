"""Cosmos implementation of the sandbox store (PRP-87 item 6 split from repository)."""

from __future__ import annotations

from typing import Any

from azure.core.exceptions import AzureError
from azure.cosmos.aio import CosmosClient
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from neurosphere_core.errors import (
    DependencyTransientError,
    NotFoundError,
)

from neurosphere_api.sandbox.repository_common import require_container, require_database


class CosmosSandboxStore:
    """Async Cosmos implementation; re-checks the allowlist so it is safe even if used directly."""

    def __init__(self, client: CosmosClient) -> None:
        self._client = client

    def _container(self, database: str, container: str) -> Any:
        db_name = require_database(database)
        container_name = require_container(container)  # both checked before any client call
        return self._client.get_database_client(db_name).get_container_client(container_name)

    async def count(self, database: str, container: str, kind: str | None) -> int:
        handle = self._container(database, container)
        query = "SELECT VALUE COUNT(1) FROM c"
        params: list[dict[str, Any]] = []
        if kind is not None:
            query += " WHERE c.entity_type = @kind"
            params = [{"name": "@kind", "value": kind}]
        try:
            async for value in handle.query_items(query=query, parameters=params):
                return int(value)
        except CosmosResourceNotFoundError as exc:
            raise _not_seeded() from exc
        except AzureError as exc:
            raise _unavailable() from exc
        return 0

    async def list_items(
        self, database: str, container: str, kind: str, limit: int, offset: int
    ) -> list[dict[str, Any]]:
        handle = self._container(database, container)
        query = "SELECT * FROM c WHERE c.entity_type = @kind ORDER BY c.id OFFSET @o LIMIT @l"
        params: list[dict[str, Any]] = [
            {"name": "@kind", "value": kind},
            {"name": "@o", "value": offset},
            {"name": "@l", "value": limit},
        ]
        try:
            return [
                {k: v for k, v in item.items() if not k.startswith("_")}
                async for item in handle.query_items(query=query, parameters=params)
            ]
        except CosmosResourceNotFoundError as exc:
            raise _not_seeded() from exc
        except AzureError as exc:
            raise _unavailable() from exc

    async def clear(self, database: str, container: str) -> int:
        handle = self._container(database, container)
        deleted = 0
        try:
            ids = [i async for i in handle.query_items(query="SELECT VALUE c.id FROM c")]
            for item_id in ids:
                await handle.delete_item(item=item_id, partition_key=item_id)
                deleted += 1
        except CosmosResourceNotFoundError as exc:
            raise _not_seeded() from exc
        except AzureError as exc:
            raise _unavailable() from exc
        return deleted


#: Reason code of a local stack whose sandbox database or container was never created.
NOT_SEEDED = "sandbox_not_seeded"


def _not_seeded() -> NotFoundError:
    """A missing database or container is a state (nothing was seeded), not a failing store."""
    return NotFoundError("the sandbox has not been seeded", reason=NOT_SEEDED)


def _unavailable() -> DependencyTransientError:
    return DependencyTransientError(
        "sandbox store is unavailable", reason="sandbox_store_unavailable"
    )
