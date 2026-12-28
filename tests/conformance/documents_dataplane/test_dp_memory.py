"""The data-plane check tables on the in-memory twins, and a broken twin per family.

The lifecycle backends have no in-memory implementation; ``test_dp_cosmos_fake.py`` runs their
table (and a broken one) on the Cosmos classes.
"""

from __future__ import annotations

from typing import Any

import pytest
from dp_support import checks_of, names
from neurosphere_core.admin.estate import (
    InMemoryConnectorLeaseStore,
    InMemoryConnectorStatusRepository,
    InMemoryUsageReportRepository,
)
from neurosphere_core.aggregates.store import InMemoryAggregateStore
from neurosphere_core.interactions.cosmos_index import InMemoryInteractionIndex
from neurosphere_core.interactions.policy_store import InMemoryCapturePolicyStore
from neurosphere_core.ledger.store import InMemoryLedgerStore
from neurosphere_core.notifications.outbox import InMemoryOutboxStore
from neurosphere_workers.ingestion.fakes import FakeMarkerStore, FakeWatermarkStore
from neurosphere_workers.projections.catalog.quarantine import InMemoryCandidateQuarantine

MEMORY_FAMILIES = [(f, n) for f, n in names() if f != "lifecycle_delete"]


def _quarantine(sink: Any) -> Any:
    async def read(customer_id: str, domain_id: str) -> list[Any]:
        return [
            r
            for r in sink.records.values()
            if r.customer_id == customer_id and r.domain_id == domain_id
        ]

    return sink, read


def _estate() -> Any:
    leases = InMemoryConnectorLeaseStore()
    return leases, InMemoryConnectorStatusRepository(leases), InMemoryUsageReportRepository(leases)


WORLDS: dict[str, Any] = {
    "ledger": InMemoryLedgerStore,
    "aggregates": InMemoryAggregateStore,
    "ingestion": lambda: (FakeMarkerStore(), FakeWatermarkStore()),
    "quarantine": lambda: _quarantine(InMemoryCandidateQuarantine()),
    "interaction": InMemoryInteractionIndex,
    "capture_policy": InMemoryCapturePolicyStore,
    "notification": InMemoryOutboxStore,
    "estate": _estate,
}


@pytest.mark.parametrize(
    ("family", "name"), MEMORY_FAMILIES, ids=[f"{f}-{n}" for f, n in MEMORY_FAMILIES]
)
async def test_in_memory_passes(family: str, name: str) -> None:
    await checks_of(family).CHECKS[name](WORLDS[family]())


# -- each table can fail ---------------------------------------------------------------------------


class _LedgerIgnoringVersions(InMemoryLedgerStore):
    async def write_entry(self, entry: Any, expected_version: str | None) -> bool:
        current = await self.read_entry(entry.customer_id, entry.id)
        if expected_version is not None and current is not None:
            expected_version = current.version
        return await super().write_entry(entry, expected_version)


class _AggregatesNeverDeleting(InMemoryAggregateStore):
    async def replace_bucket(
        self, customer_id: str, domain_id: str, grain: Any, start: str, docs: Any
    ) -> None:
        for doc in docs:
            self._docs[(customer_id, doc.id)] = doc


class _WatermarkGoingBack(FakeWatermarkStore):
    async def advance(self, customer_id: str, source_id: str, event_time: Any) -> Any:
        self.values[(customer_id, source_id)] = event_time
        return event_time


class _QuarantineKeepingReplays(InMemoryCandidateQuarantine):
    async def write(self, record: Any) -> None:
        self.records[f"{record.id}-{len(self.records)}"] = record


class _IndexAcrossDomains(InMemoryInteractionIndex):
    async def query(self, query: Any) -> Any:
        for key, doc in list(self.documents.items()):
            if key[0] == query.customer_id:
                self.documents[key] = {**doc, "domain_id": query.domain_id}
        return await super().query(query)


class _PolicyIgnoringEtags(InMemoryCapturePolicyStore):
    async def replace(self, policy: Any, *, if_match: str) -> Any:
        current = await self.get(policy.policy_id, customer_id=policy.customer)
        return await super().replace(policy, if_match=current.etag if current else if_match)


class _OutboxIgnoringEtags(InMemoryOutboxStore):
    async def replace(self, entry: Any, delivery: Any) -> Any:
        return self._stamp(delivery)


class _StatusUnfenced(InMemoryConnectorStatusRepository):
    async def save(self, status: Any, *, lease: Any, now: Any) -> None:
        await self.save_static(status)


def _unfenced() -> Any:
    leases = InMemoryConnectorLeaseStore()
    return leases, _StatusUnfenced(leases), InMemoryUsageReportRepository(leases)


def _going_back() -> Any:
    return FakeMarkerStore(), _WatermarkGoingBack()


BROKEN: dict[str, tuple[Any, str]] = {
    "ledger": (_LedgerIgnoringVersions, "version_guards_the_replace"),
    "aggregates": (_AggregatesNeverDeleting, "replace_bucket_leaves_exactly_the_docs"),
    "ingestion": (_going_back, "watermark_is_monotonic"),
    "quarantine": (lambda: _quarantine(_QuarantineKeepingReplays()), "a_replay_leaves_one_record"),
    "interaction": (_IndexAcrossDomains, "customers_and_domains_never_cross"),
    "capture_policy": (_PolicyIgnoringEtags, "replace_needs_the_current_etag"),
    "notification": (_OutboxIgnoringEtags, "replace_is_a_compare_and_swap"),
    "estate": (_unfenced, "a_stale_writer_is_fenced"),
}


@pytest.mark.parametrize("family", sorted(BROKEN))
async def test_a_broken_twin_fails_its_check(family: str) -> None:
    make, name = BROKEN[family]
    with pytest.raises((AssertionError, pytest.fail.Exception)):
        await checks_of(family).CHECKS[name](make())
