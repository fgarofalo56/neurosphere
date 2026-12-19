"""PRP-120 AC5 and AC7: label status says connected, partial or not connected, never more."""

from __future__ import annotations

from catalog_api_helpers import STEWARD_FINANCE, VIEWER  # pyright: ignore[reportMissingImports]
from labels_api_support import (  # pyright: ignore[reportMissingImports]
    put_mapping,
    seeded,
    status,
)


def by_system(body: dict) -> dict:
    return {s["system"]: s for s in body["systems"]}


def test_without_connectors_every_system_is_not_connected() -> None:
    api = seeded()
    body = status(api, VIEWER).json()
    assert body["state"] == "not_connected"
    systems = by_system(body)
    assert set(systems) == {"purview", "unity_catalog"}
    assert systems["purview"]["state"] == "not_connected"
    assert systems["purview"]["end_of_support"] == "2027-11-12"
    assert "retiring" in systems["purview"]["limitations"]
    assert systems["unity_catalog"]["end_of_support"] is None
    # The two finance assets count, the operations asset does not.
    assert systems["purview"]["assets_in_scope"] == 2
    assert systems["purview"]["assets_matched"] == 1


def test_unmapped_labels_are_counted_and_fall_after_a_mapping() -> None:
    api = seeded()
    assert by_system(status(api, VIEWER).json())["purview"]["unmapped_labels"] == 2
    put_mapping(api, STEWARD_FINANCE)
    assert by_system(status(api, VIEWER).json())["purview"]["unmapped_labels"] == 1


def test_a_missing_store_degrades_to_not_connected_and_does_not_fail() -> None:
    api = seeded(with_store=False)
    response = status(api, VIEWER)
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "not_connected"


def test_the_status_read_is_audited_without_labels() -> None:
    import asyncio

    api = seeded()
    status(api, VIEWER)
    records = asyncio.run(api.audit_records())
    assert any(r.operation == "catalog.label_status" for r in records)
    text = " ".join(str(r) for r in records)
    assert "ops-only" not in text
