"""Allowed-read audit on ``/catalog/access/could`` (PRP-119 criterion 7): domains and count only."""

from __future__ import annotations

import json
from typing import Any

import pytest
from authz.authz_helpers import FINANCE  # pyright: ignore[reportMissingImports]
from catalog_could_support import (  # pyright: ignore[reportMissingImports]
    COULD,
    asset_id,
    build_world,
    identity_id,
)
from neurosphere_core.audit import ALLOW_DETAIL, sha256_digest
from ui_adapters_api.adapter_support import (  # pyright: ignore[reportMissingImports]
    VIEWER,
    World,
    agent_id,
)

SENTINEL = "zq-sentinel-class-119"
FIN_CHAIN = "contoso.finance"


@pytest.fixture
def world() -> World:
    return build_world()


def _allowed(world: World) -> list[Any]:
    return [
        r
        for r in world.records(FIN_CHAIN)
        if r.kind == "after" and r.outcome is not None and r.outcome.detail == ALLOW_DETAIL
    ]


def test_one_record_with_domains_and_count_only(world: World) -> None:
    body = {"sensitivity_categories": ["pii"], "classifications": [SENTINEL]}
    response = world.post(VIEWER, COULD, {**body, "classifications": ["restricted", SENTINEL]})
    assert response.status_code == 200, response.text
    count = len(response.json()["rows"])
    records = _allowed(world)
    assert len(records) == 1
    record = records[0]
    assert record.operation == "catalog.could_access"
    assert record.subject.target.canonical_id == FINANCE
    assert record.subject.state_digest.root == sha256_digest(
        {"domain_ids": [FINANCE], "result_count": count}
    )
    dumped = json.dumps(record.model_dump(mode="json"))
    for secret in (SENTINEL, asset_id("customers"), identity_id("wi-fin"), agent_id("fin-a1")):
        assert secret not in dumped
    assert "Asset customers" not in dumped and "westeurope" not in dumped


def test_a_refused_request_appends_no_allowed_record(world: World) -> None:
    assert world.post(VIEWER, COULD, {"sensitivity_categories": ["bogus"]}).status_code == 422
    assert _allowed(world) == []
