"""PRP-83 item 3: allowed-read audit on catalog entity get, list and export."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

import pytest
from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]
from neurosphere_core.audit import ALLOW_DETAIL, AuditRepository, InMemoryAuditStore, sha256_digest
from ui_adapters_api.adapter_support import (  # pyright: ignore[reportMissingImports]
    STEWARD_BOTH,
    VIEWER,
    World,
    agent_doc,
    agent_id,
    make_world,
)

ENTITIES = "/api/v1/catalog/entities"
EXPORT = "/api/v1/catalog/export"
FIN_CHAIN = "contoso.finance"


@pytest.fixture
def world() -> World:
    w = make_world()
    w.seed(
        agent_doc("fin-bot", FINANCE),
        agent_doc("fin-helper", FINANCE),
        agent_doc("ops-bot", OPERATIONS),
    )
    return w


def _allowed(world: World, chain: str, operation: str) -> list[Any]:
    return [
        r
        for r in world.records(chain)
        if r.kind == "after"
        and r.outcome is not None
        and r.outcome.detail == ALLOW_DETAIL
        and r.operation == operation
    ]


def test_entity_get_records_the_domain_and_one_result(world: World) -> None:
    entity_id = agent_id("fin-bot")
    response = world.get(VIEWER, f"{ENTITIES}/{quote(entity_id, safe=':')}")
    assert response.status_code == 200, response.text
    records = _allowed(world, FIN_CHAIN, "catalog.entity_read")
    assert len(records) == 1
    assert records[0].subject.target.canonical_id == FINANCE
    assert records[0].subject.state_digest.root == sha256_digest(
        {"domain_ids": [FINANCE], "result_count": 1}
    )
    assert entity_id not in json.dumps(records[0].model_dump(mode="json"))


def test_entity_get_of_an_out_of_scope_entity_records_no_read(world: World) -> None:
    response = world.get(VIEWER, f"{ENTITIES}/{quote(agent_id('ops-bot'), safe=':')}")
    assert response.status_code in {403, 404}
    assert _allowed(world, FIN_CHAIN, "catalog.entity_read") == []
    assert _allowed(world, "contoso.operations", "catalog.entity_read") == []


def test_entity_list_records_domains_and_count_only(world: World) -> None:
    response = world.get(STEWARD_BOTH, ENTITIES)
    assert response.status_code == 200, response.text
    count = len(response.json()["items"])
    assert count >= 3
    records = [
        r
        for chain in ("contoso.read-audit", FIN_CHAIN, "contoso.operations")
        for r in _allowed(world, chain, "catalog.entity_list")
    ]
    assert len(records) == 1
    assert records[0].subject.state_digest.root == sha256_digest(
        {"domain_ids": sorted([FINANCE, OPERATIONS]), "result_count": count}
    )
    dumped = json.dumps(records[0].model_dump(mode="json"))
    assert "fin-bot" not in dumped and "fin-helper" not in dumped


def test_export_is_audited_with_the_export_permission(world: World) -> None:
    response = world.get(STEWARD_BOTH, EXPORT)
    assert response.status_code == 200, response.text
    body = response.json()
    records = [
        r
        for chain in ("contoso.read-audit", FIN_CHAIN, "contoso.operations")
        for r in _allowed(world, chain, "catalog.export")
    ]
    assert len(records) == 1
    assert records[0].subject.state_digest.root == sha256_digest(
        {"domain_ids": sorted(body["domains"]), "result_count": len(body["items"])}
    )


def test_a_failing_audit_store_never_changes_the_read(world: World) -> None:
    class Failing(AuditRepository):
        def __init__(self) -> None:
            super().__init__(InMemoryAuditStore())

        async def append(self, chain_id: str, draft: Any) -> Any:  # type: ignore[override]
            raise ConnectionError("audit store down")

    healthy = world.get(VIEWER, ENTITIES)
    world.h.app.state.audit_repository = Failing()
    degraded = world.get(VIEWER, ENTITIES)
    assert degraded.status_code == healthy.status_code == 200
    assert degraded.json() == healthy.json()
    entity = world.get(VIEWER, f"{ENTITIES}/{quote(agent_id('fin-bot'), safe=':')}")
    assert entity.status_code == 200
