"""PRP-109 D4 against the Cosmos vNext emulator: a burst of concurrent appends to one chain
through one repository (one API process, e.g. one ingest batch) all land, contiguous and
verifiable. Before the per-chain lock this burst failed closed with ``audit_write_failed``.
"""

from __future__ import annotations

import asyncio
import base64
import uuid

import pytest
from azure.cosmos import PartitionKey
from neurosphere_core.audit import AuditRepository
from neurosphere_core.audit.cosmos_store import PARTITION_KEY_PATH, CosmosAuditStore
from neurosphere_core.clients import ClientLifetime, create_cosmos_client
from neurosphere_core.cloud import Settings

from .audit_helpers import mixed_drafts

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _emulator_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_ENV", "local")
    # 127.0.0.1, not localhost: localhost resolves to ::1 first and Docker's IPv6 forward flakes.
    monkeypatch.setenv("NS_COSMOS_ENDPOINT", "http://127.0.0.1:8081")
    monkeypatch.setenv("NS_COSMOS_KEY", base64.b64encode(b"emulator-ignores-this").decode())


async def test_emulator_concurrent_burst_on_one_chain_all_lands() -> None:
    chain = f"it.burst-{uuid.uuid4().hex[:12]}"
    async with ClientLifetime() as lifetime:
        client = create_cosmos_client(Settings(env="local"), lifetime=lifetime)
        db = await client.create_database_if_not_exists("ns_audit_it")
        await db.create_container_if_not_exists(
            "audit", partition_key=PartitionKey(path=PARTITION_KEY_PATH)
        )
        store = CosmosAuditStore.from_client(client, database="ns_audit_it", container="audit")
        repo = AuditRepository(store)
        records = await asyncio.gather(*(repo.append(chain, d) for d in mixed_drafts(12)))
        assert sorted(r.sequence for r in records) == list(range(12))
        stored = await repo.read_range(chain, limit=500)
        assert [r.sequence for r in stored] == list(range(12))
        result = await repo.verify(chain)
        assert result.ok and result.records_checked == 12
