"""Issue #540: ``ingestion`` and ``attention`` in the system status, and the checklist item."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pytest
from neurosphere_api.admin.system.ingestion import derive_ingestion
from neurosphere_api.sources_status import SourceStatusPlane, configure_source_status
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.sources_status import (
    ConfiguredConnector,
    ConnectorRunStatus,
    ConnectorSummary,
    InMemorySourceStatusRepository,
)
from system_harness import (  # pyright: ignore[reportMissingImports]
    CONTROL,
    SystemWorld,
    configure_env,
)

NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
CUSTOMER = "contoso"


@pytest.fixture(autouse=True)
def _auth(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_env(monkeypatch)


def _install(
    world: SystemWorld, statuses: Sequence[ConnectorRunStatus]
) -> InMemorySourceStatusRepository:
    repo = InMemorySourceStatusRepository()
    for status in statuses:
        asyncio.run(repo.record(CUSTOMER, status))

    async def configs(_customer: str) -> Sequence[ConfiguredConnector]:
        return [ConfiguredConnector(kind=s.kind, enabled=True) for s in statuses]

    configure_source_status(world.composed.app, SourceStatusPlane(statuses=repo, configs=configs))
    return repo


def _run(kind: Any, state: Any, reason: str | None = None, ok: bool = False) -> ConnectorRunStatus:
    return ConnectorRunStatus(
        kind=kind,
        state=state,
        reason=reason,
        last_success_at=NOW if ok else None,
        last_attempt_at=NOW,
    )


def _status(world: SystemWorld) -> dict[str, Any]:
    response = world.get("/status")
    assert response.status_code == 200, response.text
    return response.json()


def test_a_failed_connector_run_is_failing_with_its_reason_code_and_needs_attention() -> None:
    world = SystemWorld.build()
    ready_before = _status(world)["ready"]
    _install(
        world,
        [
            _run("gateway_poll", "ok", ok=True),
            _run("foundry_discovery", "failed", "worker_domain_access_missing"),
        ],
    )
    body = _status(world)
    assert body["ingestion"] == {"state": "failing", "reason": "worker_domain_access_missing"}
    assert body["attention"] is True
    assert body["ready"] is ready_before  # the component registry is untouched
    item = _checklist(world)["ingestion.sources"]
    assert item["status"] == "error" and item["reason"] == "worker_domain_access_missing"


def test_no_connector_that_ever_succeeded_is_no_data() -> None:
    world = SystemWorld.build()
    _install(world, [_run("gateway_poll", "idle"), _run("billing_export", "not_configured")])
    body = _status(world)
    assert body["ingestion"] == {"state": "no_data", "reason": "no_successful_run"}
    assert body["attention"] is True
    item = _checklist(world)["ingestion.sources"]
    assert item["status"] == "missing" and item["reason"] == "no_successful_run"


def test_a_successful_connector_and_no_failure_is_ok_and_clears_attention() -> None:
    world = SystemWorld.build()
    _install(world, [_run("gateway_poll", "ok", ok=True), _run("billing_export", "idle")])
    body = _status(world)
    assert body["ingestion"] == {"state": "ok", "reason": None}
    assert body["attention"] is (not body["ready"])
    item = _checklist(world)["ingestion.sources"]
    assert item["status"] == "complete" and item["reason"] is None


def test_without_a_source_status_plane_the_state_is_reported_not_guessed() -> None:
    world = SystemWorld.build()
    body = _status(world)
    assert body["ingestion"] == {"state": "no_data", "reason": "source_status_unavailable"}
    assert body["attention"] is True


def test_an_unreadable_status_store_is_reported_not_raised() -> None:
    world = SystemWorld.build()
    repo = _install(world, [])
    repo.fail_with(DependencyTransientError("down", reason="store_down"))
    body = _status(world)
    assert body["ingestion"] == {"state": "no_data", "reason": "source_status_unavailable"}


def test_a_failing_source_never_changes_readyz() -> None:
    world = SystemWorld.build()
    client = world.composed.client()
    before = client.get("/readyz")
    _install(world, [_run("gateway_poll", "failed", "tick_error")])
    assert _status(world)["ingestion"]["state"] == "failing"
    after = client.get("/readyz")
    assert after.status_code == before.status_code
    assert after.json() == before.json()


def test_the_ingestion_body_holds_a_code_never_an_id_host_or_name() -> None:
    world = SystemWorld.build()
    _install(world, [_run("gateway_poll", "failed", "tick_error")])
    ingestion = _status(world)["ingestion"]
    assert set(ingestion) == {"state", "reason"}
    assert CONTROL not in str(ingestion)


def _summary(kind: Any, state: Any, reason: str | None, ok: bool) -> ConnectorSummary:
    return ConnectorSummary(
        kind=kind,
        state=state,
        reason=reason,
        last_success_at=NOW if ok else None,
        last_attempt_at=NOW,
    )


def test_derive_uses_a_run_failed_code_when_the_failure_has_no_reason() -> None:
    health = derive_ingestion([_summary("gateway_poll", "failed", None, False)])
    assert (health.state, health.reason) == ("failing", "run_failed")


def _checklist(world: SystemWorld) -> dict[str, dict[str, Any]]:
    response = world.get("/checklist")
    assert response.status_code == 200, response.text
    return {i["item_id"]: i for i in response.json()["items"]}
