"""Cosmos apply-record lookup (PRP-88 item 5 split from ``records``)."""

from __future__ import annotations

from azure.cosmos.aio import CosmosClient
from neurosphere_core.gateway import DEFAULT_GATEWAY_CONTAINER, CosmosGatewayRecordStore

from neurosphere_workers.publication.records_common import RecordedApply

__all__ = ["CosmosApplyRecordLookup"]


class CosmosApplyRecordLookup:
    """Partitioned reads over the ``gateways`` container the executor writes to."""

    def __init__(
        self,
        client: CosmosClient,
        *,
        database: str,
        container: str = DEFAULT_GATEWAY_CONTAINER,
    ) -> None:
        self._client = client
        self._database = database
        self._container = container

    @property
    def database(self) -> str:
        return self._database

    @property
    def container(self) -> str:
        return self._container

    def for_domain(
        self, customer_id: str, domain_id: str
    ) -> CosmosGatewayRecordStore[RecordedApply]:
        return CosmosGatewayRecordStore.from_client(
            self._client,
            database=self._database,
            customer_id=customer_id,
            domain_id=domain_id,
            model=RecordedApply,
            container=self._container,
        )
