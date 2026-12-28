"""Checks every ledger and catalog lifecycle ``DocumentBackend`` must pass.

``world`` has ``ledger(customer)`` and ``catalog(cloud, customer)`` (the backends),
``seed_ledger(doc)`` and ``seed_catalog(doc)``. Documents are the stored shapes.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from neurosphere_core.errors import CapabilityUnavailableError

AT = "2026-10-01T12:00:00.000000Z"


def _customer() -> str:
    return f"c{uuid.uuid4().hex[:12]}"


def entry(customer: str, record_id: str, doc_type: str = "entry") -> dict[str, Any]:
    return {
        "id": record_id,
        "doc_type": doc_type,
        "cloud": "commercial",
        "customer_id": customer,
        "domain_id": "dom-a",
        "cost_category": "model_inference",
        "occurred_at": AT,
        "secret_field": "not exported",
    }


def node(
    customer: str, record_id: str, doc_type: str = "entity", cloud: str = "commercial"
) -> dict[str, Any]:
    return {
        "id": record_id,
        "doc_type": doc_type,
        "ref": "r",
        "cloud": cloud,
        "customer_id": customer,
        "domain_id": "dom-a",
        "domain": f"{cloud}:{customer}:dom-a",
        "body": {"created_at": AT},
    }


async def check_ledger_read_page_remove(world: Any) -> None:
    customer = _customer()
    for record_id in ("e-2", "e-1", "e-3"):
        await world.seed_ledger(entry(customer, record_id))
    await world.seed_ledger(entry(customer, "a-1", "allocation"))
    backend = world.ledger(customer)
    record = await backend.read("e-1")
    assert (record["data_class"], record["doc_type"]) == ("ledger_entry", "entry")
    assert record["created_at"].isoformat() == "2026-10-01T12:00:00+00:00"
    assert await backend.read("a-1") is None
    assert [r["id"] for r in await backend.page("ledger_entry", 2, None)] == ["e-1", "e-2"]
    assert [r["id"] for r in await backend.page("ledger_entry", 2, "e-2")] == ["e-3"]
    assert await backend.page("audit", 10, None) == []
    assert await backend.page_by_subject("anyone", 10, None) == []
    projected = await backend.project("e-1")
    assert projected["cost_category"] == "model_inference"
    assert "secret_field" not in projected
    await backend.remove("e-1")
    await backend.remove("e-1")
    await backend.remove("a-1")  # not an entry: left alone
    assert await backend.read("e-1") is None
    assert [r["id"] for r in await backend.page("ledger_entry", 9, None)] == ["e-2", "e-3"]
    with pytest.raises(CapabilityUnavailableError):
        await backend.redact_subject("e-2")


async def check_ledger_is_bound_to_one_customer(world: Any) -> None:
    one, two = _customer(), _customer()
    await world.seed_ledger(entry(one, "e-1"))
    backend = world.ledger(two)
    assert await backend.read("e-1") is None
    assert await backend.project("e-1") == {}
    assert await backend.page("ledger_entry", 10, None) == []
    await backend.remove("e-1")
    assert await world.ledger(one).read("e-1") is not None


async def check_catalog_read_page_remove(world: Any) -> None:
    customer = _customer()
    ids = [f"{customer}-{n}" for n in (2, 1, 3)]
    for record_id in ids:
        await world.seed_catalog(node(customer, record_id))
    edge_id = f"{customer}-edge"
    await world.seed_catalog(node(customer, edge_id, "edge"))
    backend = world.catalog("commercial", customer)
    first = f"{customer}-1"
    assert (await backend.read(first))["data_class"] == "catalog_entity"
    page = await backend.page("catalog_entity", 2, None)
    assert [r["id"] for r in page] == [first, f"{customer}-2"]
    page = await backend.page("catalog_entity", 2, page[-1]["id"])
    assert [r["id"] for r in page] == [f"{customer}-3"]
    assert [r["id"] for r in await backend.page("catalog_edge", 9, None)] == [edge_id]
    assert await backend.page("catalog_audit", 9, None) == []
    assert await backend.page("ledger_entry", 9, None) == []
    assert set(await backend.project(first)) == {
        "id",
        "doc_type",
        "ref",
        "cloud",
        "customer_id",
        "domain_id",
    }
    await backend.remove(first)
    await backend.remove(first)
    assert await backend.read(first) is None
    assert await backend.read(f"{customer}-2") is not None


async def check_catalog_is_bound_to_cloud_and_customer(world: Any) -> None:
    one, two = _customer(), _customer()
    record_id = f"{one}-x"
    await world.seed_catalog(node(one, record_id))
    for backend in (world.catalog("commercial", two), world.catalog("government", one)):
        assert await backend.read(record_id) is None
        assert await backend.page("catalog_entity", 9, None) == []
        await backend.remove(record_id)
    assert await world.catalog("commercial", one).read(record_id) is not None


CHECKS = {
    name.removeprefix("check_"): check
    for name, check in list(globals().items())
    if name.startswith("check_")
}
