"""Cosmos NoSQL :class:`~neurosphere_core.incidents.store.IncidentDocuments` (azure-cosmos aio).

Containers ``alert_rules`` and ``incidents`` (declared by PRP-127 in
``neurosphere_core.stores.containers``; this module never creates them), hierarchical partition
key ``/customer_id`` + ``/domain_id``. The Cosmos ``_etag`` is the store ETag; replace is
``IfNotModified`` (412/404 -> ``stale_version`` ``incident_document_modified``), create is
create-only (409 -> ``incident_document_exists``), which is what makes two racing evaluators
open one incident. Queries are parameterized; field names come from the stores and are checked
against a fixed grammar. One ``ORDER BY`` field only (the emulator refuses multi-field ordering
without an index). The customer-wide query (rules) is cross-partition and filtered by customer.

Outages -> ``dependency_transient`` ``incident_store_unavailable``; 429 -> ``rate_limited``.
Messages never echo SDK text or documents.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Final, NoReturn

from azure.core import MatchConditions
from azure.cosmos.aio import ContainerProxy
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosHttpResponseError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

from neurosphere_core.errors import (
    DependencyTransientError,
    NeuroSphereError,
    RateLimitedError,
    StaleVersionError,
)
from neurosphere_core.incidents.models import DOCUMENT_EXISTS, DOCUMENT_MODIFIED
from neurosphere_core.incidents.store import (
    MAX_QUERY_LIMIT,
    DocQuery,
    IncidentStores,
    incident_stores_over,
)

__all__ = [
    "INCIDENT_CONTAINER",
    "RULE_CONTAINER",
    "STORE_UNAVAILABLE",
    "CosmosIncidentDocuments",
    "incident_stores_on_database",
]

RULE_CONTAINER: Final = "alert_rules"
INCIDENT_CONTAINER: Final = "incidents"
STORE_UNAVAILABLE: Final = "incident_store_unavailable"
_FIELD: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

Row = tuple[dict[str, Any], str]


def _raise_mapped(exc: Exception) -> NoReturn:
    if isinstance(exc, NeuroSphereError):
        raise exc
    if isinstance(exc, CosmosHttpResponseError) and exc.status_code == 429:
        raise RateLimitedError(1, "incident store throttled the request") from exc
    raise DependencyTransientError(
        "incident store is unavailable", reason=STORE_UNAVAILABLE
    ) from exc


def _field(name: str) -> str:
    if not _FIELD.fullmatch(name):
        raise ValueError("invalid query field")
    return name


def _row(raw: Mapping[str, Any]) -> Row:
    etag = str(raw.get("_etag", ""))
    return {k: v for k, v in raw.items() if not k.startswith("_")}, etag


def _sql(query: DocQuery, customer_id: str | None) -> tuple[str, list[dict[str, Any]]]:
    limit = max(1, min(query.limit, MAX_QUERY_LIMIT))
    clauses = ["c.doc_type = @doc_type"]
    params: list[dict[str, Any]] = [
        {"name": "@limit", "value": limit},
        {"name": "@doc_type", "value": query.doc_type},
    ]
    if customer_id is not None:
        clauses.append("c.customer_id = @customer")
        params.append({"name": "@customer", "value": customer_id})
    for index, (name, value) in enumerate(sorted((query.equals or {}).items())):
        clauses.append(f"c.{_field(name)} = @eq{index}")
        params.append({"name": f"@eq{index}", "value": value})
    if query.one_of is not None:
        name, values = query.one_of
        names = []
        for index, value in enumerate(values[:16]):
            names.append(f"@in{index}")
            params.append({"name": f"@in{index}", "value": value})
        clauses.append(f"c.{_field(name)} IN ({', '.join(names)})")
    if query.contains is not None:
        name, value = query.contains
        clauses.append(f"ARRAY_CONTAINS(c.{_field(name)}, @member)")
        params.append({"name": "@member", "value": value})
    direction = "DESC" if query.descending else "ASC"
    sql = (
        f"SELECT TOP @limit * FROM c WHERE {' AND '.join(clauses)} "  # noqa: S608 - checked field names, values are parameters
        f"ORDER BY c.{_field(query.order_by)} {direction}"
    )
    return sql, params


class CosmosIncidentDocuments:
    """One incident or alert-rule container on Cosmos."""

    def __init__(self, container: ContainerProxy) -> None:
        self._container = container

    async def read(self, customer_id: str, domain_id: str, doc_id: str) -> Row | None:
        try:
            raw = await self._container.read_item(
                item=doc_id, partition_key=[customer_id, domain_id]
            )
        except CosmosResourceNotFoundError:
            return None
        except Exception as exc:
            _raise_mapped(exc)
        return _row(raw)

    async def create(self, document: Mapping[str, Any]) -> Row:
        try:
            raw = await self._container.create_item(body=dict(document))
        except CosmosResourceExistsError:
            raise StaleVersionError("the document exists", reason=DOCUMENT_EXISTS) from None
        except Exception as exc:
            _raise_mapped(exc)
        return _row(raw)

    async def replace(self, document: Mapping[str, Any], *, if_match: str) -> Row:
        try:
            raw = await self._container.replace_item(
                item=str(document["id"]),
                body=dict(document),
                etag=if_match,
                match_condition=MatchConditions.IfNotModified,
            )
        except (CosmosAccessConditionFailedError, CosmosResourceNotFoundError):
            raise StaleVersionError("the document changed", reason=DOCUMENT_MODIFIED) from None
        except Exception as exc:
            _raise_mapped(exc)
        return _row(raw)

    async def query(self, customer_id: str, domain_id: str, query: DocQuery) -> list[Row]:
        sql, params = _sql(query, None)
        try:
            return [
                _row(raw)
                async for raw in self._container.query_items(
                    sql, parameters=params, partition_key=[customer_id, domain_id]
                )
            ]
        except Exception as exc:
            _raise_mapped(exc)

    async def query_customer(self, customer_id: str, query: DocQuery) -> list[Row]:
        sql, params = _sql(query, customer_id)
        try:
            return [_row(raw) async for raw in self._container.query_items(sql, parameters=params)]
        except Exception as exc:
            _raise_mapped(exc)


def incident_stores_on_database(database: Any) -> IncidentStores:
    """Both stores on an aio ``DatabaseProxy`` (the builders hand their shared one)."""
    return incident_stores_over(
        CosmosIncidentDocuments(database.get_container_client(RULE_CONTAINER)),
        CosmosIncidentDocuments(database.get_container_client(INCIDENT_CONTAINER)),
    )
