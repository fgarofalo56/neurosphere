"""The Cosmos classes' own behaviour: the batch fence, lost races, errors, bad documents."""

from __future__ import annotations

import subprocess
import sys
from datetime import timedelta

import pytest
from azure.cosmos.exceptions import CosmosHttpResponseError
from neurosphere_core.admin.estate import LeaseLostError
from neurosphere_core.admin.estate.cosmos import (
    DEFAULT_STATUS_CONTAINER,
    DEFAULT_USAGE_CONTAINER,
    ESTATE_PARTITION_KEY_PATHS,
    STORE_CONTENDED,
    STORE_UNAVAILABLE,
    CosmosConnectorStatusRepository,
    CosmosUsageReportRepository,
    _check_id,
)
from neurosphere_core.errors import (
    DependencyTransientError,
    InvalidSchemaError,
    RateLimitedError,
)
from neurosphere_core.stores import containers
from pydantic import ValidationError

from .estate_fake_container import EstateFakeContainer
from .test_estate_contract import T0, TTL, report, status


def make() -> tuple[
    CosmosConnectorStatusRepository,
    CosmosUsageReportRepository,
    EstateFakeContainer,
    EstateFakeContainer,
]:
    status_box, usage_box = EstateFakeContainer(), EstateFakeContainer()
    repo = CosmosConnectorStatusRepository(status_box)  # type: ignore[arg-type]
    usage = CosmosUsageReportRepository(usage_box, repo.leases)  # type: ignore[arg-type]
    return repo, usage, status_box, usage_box


def replica(box: EstateFakeContainer) -> CosmosConnectorStatusRepository:
    """A second replica: its own store objects over the same container."""
    return CosmosConnectorStatusRepository(box)  # type: ignore[arg-type]


def test_containers_match_the_registry() -> None:
    for name in (DEFAULT_STATUS_CONTAINER, DEFAULT_USAGE_CONTAINER):
        spec = containers.container_spec(name)
        assert spec.partition_key_paths == ESTATE_PARTITION_KEY_PATHS == ("/customer_id",)
        assert spec.default_ttl is None
    assert (DEFAULT_STATUS_CONTAINER, DEFAULT_USAGE_CONTAINER) == (
        "connector_status",
        "estate_usage",
    )


async def test_a_status_save_is_one_batch_with_the_lease_check() -> None:
    repo, _, box, _ = make()
    lease = await repo.leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert lease is not None
    box.calls.clear()
    await repo.save(status(), lease=lease, now=T0)
    assert box.batches == 1
    assert "upsert_item" not in box.calls and "create_item" not in box.calls
    assert {doc_id for _, doc_id in box.docs} == {"lease:cfg-a", "status:cfg-a"}
    assert box.docs[(("acme",), "status:cfg-a")]["doc_type"] == "status"


async def test_a_takeover_between_the_lease_read_and_the_batch_writes_nothing() -> None:
    repo, _, box, _ = make()
    other = replica(box)
    a = await repo.leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert a is not None
    later = T0 + TTL + timedelta(seconds=1)

    async def takeover() -> None:
        assert await other.leases.acquire("acme", "cfg-a", "B", now=later, ttl=TTL) is not None

    box.interleave(takeover)
    # the batch's lease replace now fails with 412; the retry re-reads and finds the lease gone
    with pytest.raises(LeaseLostError):
        await repo.save(status(), lease=a, now=T0 + timedelta(seconds=1))
    assert await repo.get("acme", "cfg-a") is None


async def test_a_renewal_between_the_lease_read_and_the_batch_is_retried_and_saved() -> None:
    repo, _, box, _ = make()
    other = replica(box)
    a = await repo.leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert a is not None

    async def renew() -> None:
        await other.leases.renew(a, now=T0 + timedelta(seconds=2), ttl=TTL)

    box.interleave(renew)
    await repo.save(status(), lease=a, now=T0 + timedelta(seconds=3))
    assert (await repo.get("acme", "cfg-a")) is not None
    assert box.batches == 2  # the first batch lost the conditional replace and rolled back


async def test_a_lease_that_keeps_moving_ends_in_a_contended_error_not_a_lost_lease() -> None:
    repo, _, box, _ = make()
    other = replica(box)
    a = await repo.leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert a is not None

    async def renew() -> None:
        await other.leases.renew(a, now=T0 + timedelta(seconds=2), ttl=TTL)

    box.interleave(renew, renew, renew)
    with pytest.raises(DependencyTransientError) as raised:
        await repo.save(status(), lease=a, now=T0 + timedelta(seconds=3))
    assert raised.value.reason == STORE_CONTENDED
    assert await repo.get("acme", "cfg-a") is None


async def test_two_replicas_racing_for_a_new_lease_have_one_winner() -> None:
    repo, _, box, _ = make()
    other = replica(box)

    async def rival() -> None:
        assert await other.leases.acquire("acme", "cfg-a", "B", now=T0, ttl=TTL) is not None

    box.interleave(rival)  # B creates the document between A's read and A's create (409)
    assert await repo.leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL) is None


async def test_a_release_keeps_the_document_and_expires_it() -> None:
    repo, _, box, _ = make()
    a = await repo.leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert a is not None
    await repo.leases.release(a, now=T0 + timedelta(seconds=5))
    row = box.docs[(("acme",), "lease:cfg-a")]
    assert row["expires_at"].startswith("2026-12-14T12:00:05")
    assert "delete_item" not in box.calls


async def test_usage_loses_a_conditional_race_to_a_newer_report() -> None:
    repo, usage, _, usage_box = make()
    lease = await repo.leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert lease is not None
    assert await usage.put(report(collected="2026-12-02T01:00:00Z"), lease=lease, now=T0)
    other = CosmosUsageReportRepository(usage_box, repo.leases)  # type: ignore[arg-type]

    async def newer() -> None:
        await other.put(report(collected="2026-12-05T01:00:00Z"), lease=lease, now=T0)

    usage_box.interleave(newer)
    # our replace has a stale ETag (412); the retry compares against the winner and yields False
    assert await usage.put(report(collected="2026-12-03T01:00:00Z"), lease=lease, now=T0) is False
    stored = await usage.get("acme", "r-1")
    assert stored is not None and stored.collected_at.root == "2026-12-05T01:00:00Z"


async def test_usage_retries_a_bounded_number_of_times() -> None:
    repo, usage, _, usage_box = make()
    lease = await repo.leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert lease is not None
    await usage.put(report(), lease=lease, now=T0)
    other = CosmosUsageReportRepository(usage_box, repo.leases)  # type: ignore[arg-type]
    count = 0

    async def touch() -> None:
        nonlocal count
        count += 1
        await other.put(report(), lease=lease, now=T0)

    usage_box.interleave(touch, touch, touch, touch, touch)
    with pytest.raises(DependencyTransientError) as raised:
        await usage.put(report(), lease=lease, now=T0)
    assert raised.value.reason == STORE_CONTENDED
    assert count == 3


async def test_errors_are_mapped_without_backend_text() -> None:
    repo, usage, box, usage_box = make()
    box.fail = CosmosHttpResponseError(status_code=429, message="SECRET-BACKEND-TEXT")
    with pytest.raises(RateLimitedError) as throttled:
        await repo.get("acme", "cfg-a")
    box.fail = CosmosHttpResponseError(status_code=503, message="SECRET-BACKEND-TEXT")
    with pytest.raises(DependencyTransientError) as unavailable:
        await repo.list("acme")
    assert unavailable.value.reason == STORE_UNAVAILABLE
    usage_box.fail = RuntimeError("SECRET-BACKEND-TEXT")
    with pytest.raises(DependencyTransientError) as generic:
        await usage.get("acme", "r-1")
    for exc in (throttled.value, unavailable.value, generic.value):
        assert "SECRET-BACKEND-TEXT" not in str(exc)


async def test_a_malformed_document_does_not_break_the_list() -> None:
    repo, usage, box, usage_box = make()
    await repo.save_static(status(config_id="cfg-a", state="not_built"))
    await repo.save_static(status(config_id="cfg-b", state="idle"))
    box.docs[(("acme",), "status:cfg-a")]["state"] = "exploded"
    assert [s.config_id for s in await repo.list("acme")] == ["cfg-b"]
    assert await repo.get("acme", "cfg-a") is None
    # a malformed document is overwritten by the next static write (self-heal)
    assert await repo.save_static(status(config_id="cfg-a", state="not_built")) is True
    assert [s.config_id for s in await repo.list("acme")] == ["cfg-a", "cfg-b"]

    lease = await repo.leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert lease is not None
    await usage.put(report(report_id="r-1"), lease=lease, now=T0)
    await usage.put(report(report_id="r-2"), lease=lease, now=T0)
    usage_box.docs[(("acme",), "r-1")]["metrics"] = "nope"
    assert [r.report_id.root for r in await usage.list("acme")] == ["r-2"]


async def test_a_malformed_lease_is_taken_over_not_trusted() -> None:
    repo, _, box, _ = make()
    a = await repo.leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert a is not None
    box.docs[(("acme",), "lease:cfg-a")]["expires_at"] = "not-a-date"
    assert not await repo.leases.holds(a, now=T0)
    assert await repo.leases.acquire("acme", "cfg-a", "B", now=T0, ttl=TTL) is not None


@pytest.mark.parametrize("bad", ["a/b", "a\\b", "a?b", "a#b", "", "a\nb"])
def test_ids_cosmos_forbids_are_refused(bad: str) -> None:
    with pytest.raises(InvalidSchemaError):
        _check_id(bad)


@pytest.mark.parametrize("bad", ["a/b", "a?b", "a#b", "a b"])
def test_contract_slugs_refuse_a_forbidden_id_character(bad: str) -> None:
    """Config and report ids are slugs; none of them can carry a character Cosmos forbids."""
    with pytest.raises(ValidationError):
        status(config_id=bad)
    with pytest.raises(ValidationError):
        report(report_id=bad)


def test_the_package_init_does_not_import_the_cosmos_module() -> None:
    """Protocol users stay vendor-free: only the Cosmos module may import azure."""
    code = (
        "import sys, neurosphere_core.admin.estate as e; "
        "assert 'neurosphere_core.admin.estate.cosmos' not in sys.modules; "
        "assert not hasattr(e, 'CosmosConnectorStatusRepository')"
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr[-400:]
