"""The same check tables on the Cosmos classes, over the in-process container fakes of the core
tests. It shows what the PostgreSQL twins are held to; it says nothing about a real Cosmos account.

Families whose Cosmos queries the fakes cannot evaluate (ledger, aggregates, interaction index)
keep their own Cosmos unit suites under ``packages/core/tests``.
"""

from __future__ import annotations

import sys
from typing import Any

import pytest
from dp_support import CORE_TESTS, checks_of, load
from neurosphere_core.admin.estate.cosmos import (
    CosmosConnectorStatusRepository,
    CosmosUsageReportRepository,
)
from neurosphere_core.catalog.lifecycle_delete import CatalogLifecycleBackend
from neurosphere_core.catalog.partitioning import PartitionKeyShape
from neurosphere_core.interactions.policy_store import CosmosCapturePolicyStore
from neurosphere_core.ledger.lifecycle_delete import LedgerLifecycleBackend
from neurosphere_core.notifications.cosmos_store import CosmosOutboxStore
from neurosphere_workers.ingestion.cosmos_stores import (
    CosmosAcceptedMarkerStore,
    CosmosWatermarkStore,
)
from neurosphere_workers.projections.catalog.quarantine_cosmos import CosmosCandidateQuarantine

if str(CORE_TESTS) not in sys.path:  # the estate fake imports its base as a test package
    sys.path.append(str(CORE_TESTS))
fakes: Any = load("dp_cosmos_fake", CORE_TESTS / "hitl_cosmos" / "fake_container.py")
counting: Any = load("dp_counting_fake", CORE_TESTS / "notifications" / "fake_container.py")
estate_fakes: Any = load("dp_estate_fake", CORE_TESTS / "admin_estate" / "estate_fake_container.py")

FAMILIES = (
    "ingestion",
    "quarantine",
    "lifecycle_delete",
    "capture_policy",
    "notification",
    "estate",
)
NAMES = [(family, name) for family in FAMILIES for name in sorted(checks_of(family).CHECKS)]


class _Lifecycle:
    def __init__(self) -> None:
        self._ledger = fakes.FakeContainer(("/customer_id",))
        self._catalog = fakes.FakeContainer(("/domain",))

    def ledger(self, customer: str) -> Any:
        return LedgerLifecycleBackend(self._ledger, customer_id=customer)

    def catalog(self, cloud: str, customer: str) -> Any:
        return CatalogLifecycleBackend(
            self._catalog,
            shape=PartitionKeyShape.FLAT_DOMAIN,
            cloud=cloud,
            customer_id=customer,
        )

    async def seed_ledger(self, doc: dict[str, Any]) -> None:
        await self._ledger.create_item(body=doc)

    async def seed_catalog(self, doc: dict[str, Any]) -> None:
        await self._catalog.create_item(body=doc)


def _quarantine() -> Any:
    container = fakes.FakeContainer(("/customer_id", "/domain_id"))
    sink = CosmosCandidateQuarantine(container)

    async def read(customer_id: str, domain_id: str) -> list[Any]:
        record = checks_of("quarantine").CandidateQuarantineRecord
        return [
            record.model_validate({k: v for k, v in doc.items() if not k.startswith("_")})
            for (partition, _), doc in container.docs.items()
            if partition == (customer_id, domain_id)
        ]

    return sink, read


def _estate() -> Any:
    statuses = CosmosConnectorStatusRepository(estate_fakes.EstateFakeContainer())
    usage = CosmosUsageReportRepository(estate_fakes.EstateFakeContainer(), statuses.leases)
    return statuses.leases, statuses, usage


WORLDS: dict[str, Any] = {
    "ingestion": lambda: (
        CosmosAcceptedMarkerStore(fakes.FakeContainer(("/customer_id",))),
        CosmosWatermarkStore(fakes.FakeContainer(("/customer_id",))),
    ),
    "quarantine": _quarantine,
    "lifecycle_delete": _Lifecycle,
    "capture_policy": lambda: CosmosCapturePolicyStore(fakes.FakeContainer(("/customer_id",))),
    "notification": lambda: CosmosOutboxStore(counting.FakeContainer(("/customer_id",))),
    "estate": _estate,
}


@pytest.mark.parametrize(("family", "name"), NAMES, ids=[f"{f}-{n}" for f, n in NAMES])
async def test_cosmos_over_a_fake_container_passes(family: str, name: str) -> None:
    await checks_of(family).CHECKS[name](WORLDS[family]())


async def test_a_lifecycle_backend_that_ignores_the_cursor_fails() -> None:
    class _Broken(_Lifecycle):
        def ledger(self, customer: str) -> Any:
            backend = super().ledger(customer)
            page = backend.page

            async def ignoring(data_class: str, limit: int, after: str | None) -> Any:
                return await page(data_class, limit, None)

            backend.page = ignoring
            return backend

    with pytest.raises(AssertionError):
        await checks_of("lifecycle_delete").CHECKS["ledger_read_page_remove"](_Broken())
