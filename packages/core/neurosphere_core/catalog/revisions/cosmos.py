"""Cosmos NoSQL revision store (azure-cosmos aio).

Container ``catalog_revisions``, hierarchical partition key ``/customer_id``, ``/domain_id``
(MultiHash, like ``catalog_review_queue``; matches ``neurosphere_core.stores.containers``). A
document is the ``EntityRevision`` JSON plus ``id`` (the revision id, URL-quoted because Cosmos
ids cannot hold ``/``). ``append`` is a create-only ``create_item``: a 409 means the entity
version already has a revision, so the stored one is read back and returned with ``created``
False (append-only: nothing is ever replaced or deleted). ``get`` is a point read when the
scope allows exactly one domain, else a bounded query; ``list`` is one bounded query over the
scope's allowed domains, cloud and customer, newest version first. Backend failures raise
``DependencyTransientError`` (reason ``catalog_revisions_unavailable``).
"""

from __future__ import annotations

import builtins
from collections.abc import Mapping
from typing import Any, Final, NoReturn
from urllib.parse import quote

from azure.cosmos import PartitionKey
from azure.cosmos.aio import ContainerProxy, CosmosClient, DatabaseProxy
from azure.cosmos.exceptions import (
    CosmosHttpResponseError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)
from neurosphere_contracts.catalog.v1.entity_revision import EntityRevision
from pydantic import ValidationError

from neurosphere_core.catalog.revisions.record import check_revision, plain
from neurosphere_core.catalog.revisions.store import (
    DEFAULT_REVISION_PAGE_SIZE,
    RevisionPage,
    clamp_limit,
    decode_cursor,
    visible,
)
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InvalidSchemaError,
    NeuroSphereError,
    RateLimitedError,
)
from neurosphere_core.scope import IdentityScope

__all__ = [
    "DEFAULT_REVISIONS_CONTAINER",
    "REVISIONS_PARTITION_KEY_PATHS",
    "CosmosRevisionStore",
    "create_revisions_container",
]

DEFAULT_REVISIONS_CONTAINER: Final = "catalog_revisions"
REVISIONS_PARTITION_KEY_PATHS: Final = ("/customer_id", "/domain_id")
_SCOPE_CLAUSES: Final = (
    "c.cloud = @cloud AND c.customer_id = @customer AND ARRAY_CONTAINS(@domains, c.domain_id)"
)


async def create_revisions_container(
    database: DatabaseProxy, container_id: str = DEFAULT_REVISIONS_CONTAINER
) -> ContainerProxy:
    """Create (or open) the revisions container (MultiHash on customer, domain)."""
    return await database.create_container_if_not_exists(
        id=container_id,
        partition_key=PartitionKey(path=list(REVISIONS_PARTITION_KEY_PATHS), kind="MultiHash"),
    )


def _doc_id(entity_id: str, version: int) -> str:
    return quote(f"{entity_id}@{version}", safe=":@=.-_")


def _body(revision: EntityRevision) -> dict[str, Any]:
    doc = revision.model_dump(mode="json")
    doc["id"] = _doc_id(plain(revision.entity_id), plain(revision.entity_version))
    return doc


def _from_row(row: Mapping[str, Any]) -> EntityRevision:
    document = {k: v for k, v in row.items() if not k.startswith("_") and k != "id"}
    try:
        revision = EntityRevision.model_validate(document)
        check_revision(revision)
    except (ValidationError, InvalidSchemaError) as exc:
        raise DependencyTransientError(
            "stored revision failed validation",
            reason="catalog_revision_record_invalid",
            upstream_invalid=True,
        ) from exc
    return revision


def _raise_mapped(exc: Exception) -> NoReturn:
    if isinstance(exc, NeuroSphereError):
        raise exc
    if isinstance(exc, CosmosHttpResponseError) and exc.status_code == 429:
        raise RateLimitedError(1, "revision store throttled the request") from exc
    raise DependencyTransientError(
        "revision store unavailable", reason="catalog_revisions_unavailable"
    ) from exc


class CosmosRevisionStore:
    """:class:`neurosphere_core.catalog.revisions.store.RevisionStore` on one Cosmos container."""

    def __init__(self, container: ContainerProxy) -> None:
        self._container = container

    @classmethod
    def from_client(
        cls,
        client: CosmosClient,
        *,
        database: str,
        container: str = DEFAULT_REVISIONS_CONTAINER,
    ) -> CosmosRevisionStore:
        return cls(client.get_database_client(database).get_container_client(container))

    async def append(
        self, scope: IdentityScope, revision: EntityRevision
    ) -> tuple[EntityRevision, bool]:
        check_revision(revision)
        if not visible(scope, revision):
            raise ForbiddenError("revision is outside the caller's scope")
        try:
            await self._container.create_item(body=_body(revision))
        except CosmosResourceExistsError:
            return await self._existing(revision), False
        except Exception as exc:
            _raise_mapped(exc)
        return revision.model_copy(deep=True), True

    async def _existing(self, revision: EntityRevision) -> EntityRevision:
        try:
            row = await self._container.read_item(
                item=_doc_id(plain(revision.entity_id), plain(revision.entity_version)),
                partition_key=[plain(revision.customer_id), plain(revision.domain_id)],
            )
        except Exception as exc:  # a 409 followed by a 404 is a store fault, not "missing"
            _raise_mapped(exc)
        return _from_row(row)

    async def list(
        self,
        scope: IdentityScope,
        entity_id: str,
        *,
        limit: int = DEFAULT_REVISION_PAGE_SIZE,
        cursor: str | None = None,
    ) -> RevisionPage:
        bound = clamp_limit(limit)
        below = decode_cursor(cursor)
        if not scope.allowed_domains:
            return RevisionPage(items=())
        sql = "SELECT TOP @limit * FROM c WHERE c.entity_id = @entity AND "
        params: builtins.list[dict[str, Any]] = [
            {"name": "@limit", "value": bound + 1},
            {"name": "@entity", "value": entity_id},
        ]
        if below is not None:
            sql += "c.entity_version < @below AND "
            params.append({"name": "@below", "value": below})
        sql += _SCOPE_CLAUSES + " ORDER BY c.entity_version DESC"
        rows = await self._query(sql, params, scope)
        found = [_from_row(row) for row in rows]
        page = found[:bound]
        more = len(found) > bound
        return RevisionPage(
            items=tuple(page),
            next_cursor=str(plain(page[-1].entity_version)) if more and page else None,
        )

    async def get(
        self, scope: IdentityScope, entity_id: str, version: int
    ) -> EntityRevision | None:
        if not scope.allowed_domains:
            return None
        if len(scope.allowed_domains) == 1:
            try:
                row = await self._container.read_item(
                    item=_doc_id(entity_id, version),
                    partition_key=[scope.customer_id, scope.allowed_domains[0]],
                )
            except CosmosResourceNotFoundError:
                return None
            except Exception as exc:
                _raise_mapped(exc)
            rows: builtins.list[Mapping[str, Any]] = [row]
        else:
            sql = "SELECT TOP 1 * FROM c WHERE c.id = @id AND " + _SCOPE_CLAUSES  # noqa: S608
            rows = await self._query(
                sql, [{"name": "@id", "value": _doc_id(entity_id, version)}], scope
            )
        if not rows:
            return None
        revision = _from_row(rows[0])
        return revision if visible(scope, revision) else None

    async def _query(
        self, sql: str, parameters: builtins.list[dict[str, Any]], scope: IdentityScope
    ) -> builtins.list[Mapping[str, Any]]:
        params = [
            *parameters,
            {"name": "@cloud", "value": scope.cloud},
            {"name": "@customer", "value": scope.customer_id},
            {"name": "@domains", "value": builtins.list(scope.allowed_domains)},
        ]
        try:
            return [row async for row in self._container.query_items(sql, parameters=params)]
        except Exception as exc:
            _raise_mapped(exc)
