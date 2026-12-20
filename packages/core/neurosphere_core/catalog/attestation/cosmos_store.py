"""Cosmos NoSQL :class:`~neurosphere_core.catalog.attestation.store.AttestationDocuments`.

Containers ``attestations`` and ``attestation_campaigns`` (declared by PRP-127 in
``neurosphere_core.stores.containers``; this module never creates them), hierarchical partition
key ``/customer_id`` + ``/domain_id``. The Cosmos ``_etag`` is the store ETag; replace is
``IfNotModified``, create is create-only. There is no delete call anywhere in this module.
Queries are parameterized and run inside one partition; field names come from the stores and are
checked against a fixed grammar. Outages are ``dependency_transient``
``attestation_store_unavailable``; 429 is ``rate_limited``.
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

from neurosphere_core.catalog.attestation.models import DOCUMENT_EXISTS, DOCUMENT_MODIFIED
from neurosphere_core.catalog.attestation.store import (
    MAX_QUERY_LIMIT,
    AttestationStore,
    AttestationStores,
    CampaignStore,
    DocQuery,
    Row,
)
from neurosphere_core.errors import (
    DependencyTransientError,
    NeuroSphereError,
    RateLimitedError,
    StaleVersionError,
)

__all__ = [
    "ATTESTATION_CONTAINER",
    "CAMPAIGN_CONTAINER",
    "PARTITION_KEY_PATHS",
    "CosmosAttestationDocuments",
    "attestation_stores_on_database",
]

ATTESTATION_CONTAINER: Final = "attestations"
CAMPAIGN_CONTAINER: Final = "attestation_campaigns"
PARTITION_KEY_PATHS: Final = ("/customer_id", "/domain_id")
_FIELD: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _raise_mapped(exc: Exception) -> NoReturn:
    if isinstance(exc, NeuroSphereError):
        raise exc
    if isinstance(exc, CosmosHttpResponseError) and exc.status_code == 429:
        raise RateLimitedError(1, "attestation store throttled the request") from exc
    raise DependencyTransientError(
        "attestation store is unavailable", reason="attestation_store_unavailable"
    ) from exc


def _field(name: str) -> str:
    if not _FIELD.fullmatch(name):
        raise ValueError("invalid query field")
    return name


def _row(raw: Mapping[str, Any]) -> Row:
    etag = str(raw.get("_etag", ""))
    return {k: v for k, v in raw.items() if not k.startswith("_")}, etag


class CosmosAttestationDocuments:
    """One attestation container on Cosmos."""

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
        limit = max(1, min(query.limit, MAX_QUERY_LIMIT))
        clauses = ["c.doc_type = @doc_type"]
        params: list[dict[str, Any]] = [
            {"name": "@limit", "value": limit},
            {"name": "@doc_type", "value": query.doc_type},
        ]
        for index, (name, value) in enumerate(sorted((query.equals or {}).items())):
            clauses.append(f"c.{_field(name)} = @eq{index}")
            params.append({"name": f"@eq{index}", "value": value})
        if query.contains is not None:
            name, value = query.contains
            clauses.append(f"ARRAY_CONTAINS(c.{_field(name)}, @member)")
            params.append({"name": "@member", "value": value})
        if query.after_id is not None:
            clauses.append("c.id > @after_id")
            params.append({"name": "@after_id", "value": query.after_id})
        direction = "DESC" if query.descending else "ASC"
        sql = (
            f"SELECT TOP @limit * FROM c WHERE {' AND '.join(clauses)} "  # noqa: S608 - checked field names, values are parameters
            f"ORDER BY c.{_field(query.order_by)} {direction}"
        )
        try:
            rows = [
                _row(raw)
                async for raw in self._container.query_items(
                    sql, parameters=params, partition_key=[customer_id, domain_id]
                )
            ]
        except Exception as exc:
            _raise_mapped(exc)
        return rows


def attestation_stores_on_database(database: Any) -> AttestationStores:
    """The two stores on an aio ``DatabaseProxy`` (the API builder hands its shared one)."""
    return AttestationStores(
        campaigns=CampaignStore(
            CosmosAttestationDocuments(database.get_container_client(CAMPAIGN_CONTAINER))
        ),
        attestations=AttestationStore(
            CosmosAttestationDocuments(database.get_container_client(ATTESTATION_CONTAINER))
        ),
    )
