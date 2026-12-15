"""ConnectorBinding, InventoryPorts and the sink protocols (PRP-117 clarification 13)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import pytest
from neurosphere_connector import (
    BindingEnvironment,
    ConnectorBinding,
    EdgeUpsertSink,
    EntityFieldSink,
    InventoryPorts,
    InventorySink,
)
from neurosphere_connector.binding import RESERVED_EXTRA_KEYS


class _Create:
    async def create(
        self, *, entity_kind: str, natural_key: str, attributes: Mapping[str, Any]
    ) -> bool:
        return True


class _Fields:
    async def update_fields(
        self, *, entity_id: str, fields: Mapping[str, object], expected_etag: str | None = None
    ) -> bool:
        return True


class _Edges:
    async def upsert(self, edge: Mapping[str, object]) -> str:
        return "created"

    async def end_date(self, *, edge_id: str, ended_at: str) -> bool:
        return True


def test_protocols_are_runtime_checkable() -> None:
    assert isinstance(_Create(), InventorySink)
    assert isinstance(_Fields(), EntityFieldSink)
    assert isinstance(_Edges(), EdgeUpsertSink)
    assert not isinstance(object(), EdgeUpsertSink)


def test_inventory_ports_default_to_create_only() -> None:
    ports = InventoryPorts(create=_Create())
    assert ports.update_fields is None
    assert ports.upsert_edges is None
    with pytest.raises(AttributeError):
        ports.create = _Create()  # type: ignore[misc]


def test_binding_hooks_are_optional_and_reserved_keys_are_named() -> None:
    binding = ConnectorBinding(kind="demo")
    assert binding.targets is None
    assert binding.inventory is None
    assert binding.extras is None
    assert {"targets", "update_fields", "upsert_edges"} == RESERVED_EXTRA_KEYS


async def test_hooks_may_be_sync_or_async() -> None:
    async def targets(env: BindingEnvironment) -> list[str]:
        return [env.config_id]

    def extras(env: BindingEnvironment) -> dict[str, object]:
        return {"x": env.customer_id}

    binding = ConnectorBinding(kind="demo", targets=targets, extras=extras)
    ports = InventoryPorts(create=_Create())
    env = BindingEnvironment(
        catalog=object(),  # type: ignore[arg-type]
        clock=lambda: datetime(2026, 1, 1, tzinfo=UTC),
        customer_id="acme",
        config_id="cfg",
        sinks=ports,
    )
    assert binding.targets is not None and binding.extras is not None
    assert await binding.targets(env) == ["cfg"]  # type: ignore[misc]
    assert binding.extras(env) == {"x": "acme"}
