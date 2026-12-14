"""PRP-117 item 4: the ``admin_coverage`` builder and ``GET /api/v1/admin/sources/coverage``.

Composes the REAL authz builder and the REAL ``estate`` builder over the in-memory status store.
Principals come from the connector admin harness: a customer-level admin, a domain admin and an
analyst.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from importlib.metadata import EntryPoint
from typing import Any

import pytest
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    FakeClock,
    make_validator,
)
from connectors_harness import (  # pyright: ignore[reportMissingImports]
    ANALYST,
    CUSTOMER_ADMIN,
    DOMAIN_ADMIN,
    configure_env,
    seeded_policies,
)
from neurosphere_api.admin.sources.coverage import CoveragePlane
from neurosphere_api.admin.sources.coverage.models import MAX_ENTRIES
from neurosphere_api.admin.sources.coverage.service import (
    DESCRIPTOR_GROUP,
    discover_descriptors,
    installed_descriptors,
)
from neurosphere_api.runtime import CompositionOverrides
from neurosphere_api.runtime.builders import AUDIT_REPOSITORY, BuildContext, BuilderSpec
from neurosphere_api.runtime.builders import authz as authz_builder
from neurosphere_api.runtime.builders import estate as builder
from neurosphere_core.admin.estate import (
    MAX_LIST,
    ConnectorStatus,
    InMemoryConnectorLeaseStore,
    InMemoryConnectorStatusRepository,
)
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.revocation import InMemoryRevocationStore
from neurosphere_core.errors import DependencyTransientError
from runtime_api.runtime_helpers import Composed, compose  # pyright: ignore[reportMissingImports]

PATH = "/api/v1/admin/sources/coverage"
NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
CUSTOMER = "contoso"
SCAFFOLDS = {
    "entra_identity",
    "purview",
    "unity_catalog",
    "m365_copilot",
    "github_copilot",
    "cursor",
    "openai_enterprise",
    "anthropic_claude",
    "entra_shadow_ai",
    "github_issues",
}


@pytest.fixture(autouse=True)
def _auth(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_env(monkeypatch)


class World:
    def __init__(self, composed: Composed, statuses: InMemoryConnectorStatusRepository) -> None:
        self.composed = composed
        self.statuses = statuses

    def get(self, who: str, **params: str) -> Any:
        return self.composed.client().get(PATH, headers=self.composed.auth(who), params=params)


def build(**backends: object) -> World:
    clock = FakeClock()
    statuses = InMemoryConnectorStatusRepository(InMemoryConnectorLeaseStore())
    overrides = CompositionOverrides(
        authenticator=make_validator(clock),
        policy_repository=seeded_policies(),
        revocation_store=InMemoryRevocationStore(clock=clock),
        clock=clock,
        backends={"estate_status_repository": statuses, **backends},
    )
    audit = AuditRepository(InMemoryAuditStore())

    def build_data(ctx: BuildContext) -> None:
        ctx.publish(AUDIT_REPOSITORY, audit)
        ctx.ok("audit")

    chain = (
        authz_builder.BUILDER,
        BuilderSpec("stub-data", ("audit",), build_data),
        builder.BUILDER,
    )
    return World(compose(overrides, builders=chain, clock=clock), statuses)


def stored(
    config_id: str = "m365-main", kind: str = "m365_copilot", **over: Any
) -> ConnectorStatus:
    body: dict[str, Any] = {
        "customer_id": CUSTOMER,
        "cloud": "commercial",
        "config_id": config_id,
        "connector_kind": kind,
        "display_name": "M365 Copilot",
        "state": "healthy",
        "verification_file": "docs/connectors/verification/m365-copilot.md",
        "updated_at": NOW,
    }
    body.update(over)
    return ConnectorStatus(**body)


def put(world: World, status: ConnectorStatus) -> None:
    asyncio.run(world.statuses.save_static(status))


def test_the_component_is_ok_with_a_store() -> None:
    assert build().composed.registry.get("admin_coverage").state == "ok"


def test_a_bad_override_disables_the_component_and_the_route_answers_503() -> None:
    world = build(estate_status_repository=object())
    assert world.composed.registry.get("admin_coverage").state == "disabled"
    response = world.get(CUSTOMER_ADMIN)
    assert response.status_code == 503
    assert response.json()["reason"] == "admin_coverage_unconfigured"


def test_every_installed_connector_is_listed_with_no_stored_config() -> None:
    body = build().get(CUSTOMER_ADMIN).json()
    kinds = [item["connector_kind"] for item in body["items"]]
    assert SCAFFOLDS <= set(kinds)
    assert kinds == sorted(kinds)
    assert body["truncated"] is False
    for item in body["items"]:
        assert item["config_id"] is None
        assert item["state"] == "not_configured"
        assert item["coverage_expected"] is None and item["coverage_answered"] is None
        assert item["freshness_lag_ms"] is None
        assert item["last_run_at"] is None and item["last_success_at"] is None
        assert item["verification_file"].startswith("docs/connectors/verification/")
    scaffold = next(i for i in body["items"] if i["connector_kind"] == "m365_copilot")
    assert scaffold["not_built_reason"]


def test_a_stored_status_replaces_its_descriptor_row_and_unknown_stays_null() -> None:
    world = build()
    put(
        world,
        stored(
            state="degraded",
            reason="partial_coverage",
            coverage_expected=4,
            coverage_answered=None,
            freshness_lag_ms=None,
            last_run_at=NOW,
            last_success_at=NOW,
            resume_watermark=NOW,
        ),
    )
    items = world.get(CUSTOMER_ADMIN).json()["items"]
    rows = [i for i in items if i["connector_kind"] == "m365_copilot"]
    assert len(rows) == 1
    row = rows[0]
    assert row["config_id"] == "m365-main"
    assert (row["state"], row["reason"]) == ("degraded", "partial_coverage")
    assert row["coverage_expected"] == 4
    assert row["coverage_answered"] is None and row["freshness_lag_ms"] is None
    assert row["last_success_at"] == "2026-12-14T10:00:00Z"
    assert set(row) == {
        "connector_kind",
        "display_name",
        "config_id",
        "state",
        "reason",
        "not_built_reason",
        "coverage_expected",
        "coverage_answered",
        "freshness_lag_ms",
        "last_run_at",
        "last_success_at",
        "verification_file",
    }


def test_the_response_never_carries_the_watermark_or_lease_data() -> None:
    world = build()
    put(world, stored(resume_watermark=NOW))
    text = world.get(CUSTOMER_ADMIN).text
    assert "resume_watermark" not in text and "watermark" not in text
    assert "lease" not in text and "holder" not in text and "etag" not in text.lower()
    json.loads(text)


def test_a_status_whose_connector_is_not_installed_is_still_listed() -> None:
    world = build()
    put(
        world, stored(config_id="ghost-1", kind="ghost_kind", display_name="Ghost", state="failing")
    )
    items = world.get(CUSTOMER_ADMIN).json()["items"]
    ghost = next(i for i in items if i["connector_kind"] == "ghost_kind")
    assert (ghost["display_name"], ghost["state"]) == ("Ghost", "failing")


def test_the_customer_comes_from_the_scope_not_the_request() -> None:
    world = build()
    other = stored(config_id="other-1", kind="cursor", display_name="Cursor").model_copy(
        update={"customer_id": "fabrikam"}
    )
    asyncio.run(world.statuses.save_static(other))
    items = world.get(CUSTOMER_ADMIN, customer_id="fabrikam").json()["items"]
    assert all(i["config_id"] != "other-1" for i in items)


def test_the_answer_is_bounded() -> None:
    world = build()
    for number in range(MAX_ENTRIES + 20):
        put(world, stored(config_id=f"cfg-{number:04d}", kind="cursor", display_name="Cursor"))
    body = world.get(CUSTOMER_ADMIN).json()
    assert len(body["items"]) == MAX_ENTRIES
    assert body["truncated"] is True
    assert MAX_ENTRIES < MAX_LIST


def test_roles_below_customer_control_are_denied() -> None:
    world = build()
    assert world.get(ANALYST).status_code == 403
    denied = world.get(DOMAIN_ADMIN)
    assert denied.status_code == 403
    assert denied.json()["reason"] == "customer_scope_required"
    assert world.composed.client().get(PATH).status_code == 401


def test_an_unavailable_store_is_a_503_with_a_reason_code() -> None:
    class Down(InMemoryConnectorStatusRepository):
        async def list(self, customer_id: str, *, limit: int = 200) -> Any:
            raise DependencyTransientError("down", reason="estate_store_unavailable")

    world = build(estate_status_repository=Down(InMemoryConnectorLeaseStore()))
    response = world.get(CUSTOMER_ADMIN)
    assert response.status_code == 503
    assert response.json()["reason"] == "estate_store_unavailable"


def test_a_broken_connector_package_is_skipped_not_fatal() -> None:
    good = installed_descriptors()["cursor"]
    entries = [
        EntryPoint("broken", "no_such_connector_module:DESCRIPTOR", DESCRIPTOR_GROUP),
        EntryPoint("wrong_type", "os:sep", DESCRIPTOR_GROUP),
        EntryPoint("m365_copilot", "neurosphere_connector_cursor:DESCRIPTOR", DESCRIPTOR_GROUP),
        EntryPoint("cursor", "neurosphere_connector_cursor:DESCRIPTOR", DESCRIPTOR_GROUP),
    ]
    found = discover_descriptors(entries)
    assert dict(found) == {"cursor": good}

    world = build()
    plane = CoveragePlane(statuses=world.statuses, descriptors=lambda: found)
    world.composed.app.state.estate_coverage = plane
    items = world.get(CUSTOMER_ADMIN).json()["items"]
    assert [i["connector_kind"] for i in items] == ["cursor"]
