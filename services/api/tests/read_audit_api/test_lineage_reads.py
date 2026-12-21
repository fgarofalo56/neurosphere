"""PRP-83 item 3: allowed-read audit on the catalog lineage routes."""

from __future__ import annotations

import json
from typing import Any

import pytest
from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]
from neurosphere_core.audit import ALLOW_DETAIL, sha256_digest
from ui_adapters_api.adapter_support import (  # pyright: ignore[reportMissingImports]
    VIEWER,
    World,
    agent_doc,
    agent_id,
    make_edge,
    make_world,
)

NEIGHBORS = "/api/v1/catalog/lineage/neighbors"
IMPACT = "/api/v1/catalog/lineage/impact"
BUDGET = {"timeout_ms": 1000, "limit": 20, "max_depth": 2}
FIN_CHAIN = "contoso.finance"


@pytest.fixture
def world() -> World:
    w = make_world()
    w.seed(agent_doc("fin-bot", FINANCE), agent_doc("fin-helper", FINANCE))
    w.seed_edges(make_edge("fin-bot-to-helper", "fin-bot", "fin-helper"))
    return w


def _allowed(world: World, operation: str) -> list[Any]:
    out: list[Any] = []
    for chain in (FIN_CHAIN, "contoso.read-audit", "contoso.operations"):
        out.extend(
            r
            for r in world.records(chain)
            if r.kind == "after"
            and r.outcome is not None
            and r.outcome.detail == ALLOW_DETAIL
            and r.operation == operation
        )
    return out


def test_neighbors_records_domains_and_node_count_not_ids(world: World) -> None:
    body = {"node_id": agent_id("fin-bot"), "direction": "both", "budget": BUDGET}
    response = world.post(VIEWER, NEIGHBORS, body)
    assert response.status_code == 200, response.text
    nodes = response.json()["nodes"]
    records = _allowed(world, "catalog.lineage")
    assert len(records) == 1
    assert records[0].subject.state_digest.root == sha256_digest(
        {"domain_ids": [FINANCE], "result_count": len(nodes)}
    )
    dumped = json.dumps(records[0].model_dump(mode="json"))
    assert "fin-bot" not in dumped and "fin-helper" not in dumped


def test_impact_is_audited_the_same_way(world: World) -> None:
    body = {"node_id": agent_id("fin-bot"), "direction": "downstream", "budget": BUDGET}
    response = world.post(VIEWER, IMPACT, body)
    assert response.status_code == 200, response.text
    assert len(_allowed(world, "catalog.lineage")) == 1


def test_a_denied_lineage_read_leaves_no_allowed_record(world: World) -> None:
    response = world.post(
        None, NEIGHBORS, {"node_id": agent_id("fin-bot"), "direction": "both", "budget": BUDGET}
    )
    assert response.status_code == 401
    assert _allowed(world, "catalog.lineage") == []
    assert OPERATIONS not in json.dumps([r.model_dump(mode="json") for r in world.records()])
