"""Estate stores on the compose Cosmos emulator (PRP-117 item 4).

Local evidence only: the python CI job skips the ``integration`` marker and this item did not run
it. Run: ``pytest -m integration tests/integration/estate`` with the emulator up on 127.0.0.1.
It proves what the in-process fake cannot: that the emulator accepts the transactional batch
(conditional replace of the lease plus the status upsert) and that two racing acquirers have one
winner over real optimistic concurrency.
"""

from __future__ import annotations

import asyncio
import base64
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from azure.cosmos.aio import DatabaseProxy
from neurosphere_core.admin.estate import ConnectorStatus, LeaseLostError
from neurosphere_core.admin.estate.cosmos import (
    CosmosConnectorStatusRepository,
    create_estate_containers,
)
from neurosphere_core.clients import ClientLifetime, create_cosmos_client
from neurosphere_core.cloud import Settings

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TTL = timedelta(seconds=120)


@pytest.fixture(autouse=True)
def _emulator_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_ENV", "local")
    monkeypatch.setenv("NS_COSMOS_ENDPOINT", "http://127.0.0.1:8081")
    monkeypatch.setenv("NS_COSMOS_KEY", base64.b64encode(b"emulator-ignores-this").decode())


@pytest_asyncio.fixture
async def database() -> AsyncIterator[DatabaseProxy]:
    async with ClientLifetime() as lifetime:
        client = create_cosmos_client(Settings(env="local"), lifetime=lifetime)
        db = await client.create_database_if_not_exists(f"ns_estate_{uuid.uuid4().hex[:12]}")
        try:
            await create_estate_containers(db)
            yield db
        finally:
            await client.delete_database(db.id)


def _status() -> ConnectorStatus:
    return ConnectorStatus(
        customer_id="acme",
        cloud="commercial",
        config_id="cfg-a",
        connector_kind="m365_copilot",
        display_name="M365 Copilot",
        state="healthy",
        verification_file="docs/connectors/verification/m365-copilot.md",
        updated_at=T0,
    )


async def test_batch_fence_and_lease_sequence(database: DatabaseProxy) -> None:
    repo = CosmosConnectorStatusRepository(database.get_container_client("connector_status"))
    lease = await repo.leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert lease is not None
    await repo.save(_status(), lease=lease, now=T0)
    renewed = await repo.leases.renew(lease, now=T0 + timedelta(seconds=5), ttl=TTL)
    await repo.save(_status(), lease=renewed, now=T0 + timedelta(seconds=6))
    await repo.leases.release(renewed, now=T0 + timedelta(seconds=7))
    with pytest.raises(LeaseLostError):
        await repo.save(_status(), lease=renewed, now=T0 + timedelta(seconds=8))


async def test_two_racing_acquirers_have_one_winner(database: DatabaseProxy) -> None:
    container = database.get_container_client("connector_status")
    a = CosmosConnectorStatusRepository(container).leases
    b = CosmosConnectorStatusRepository(container).leases
    won = await asyncio.gather(
        a.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL),
        b.acquire("acme", "cfg-a", "B", now=T0, ttl=TTL),
    )
    assert len([lease for lease in won if lease is not None]) == 1
