"""PRP-117 item 4: the ``admin_coverage`` builder and ``GET /api/v1/admin/sources/coverage``.

Composes the REAL authz builder and the REAL ``estate`` builder over in-memory status and config
stores. Principals come from the connector admin harness: a customer-level admin, a domain admin
and an analyst. Rows are driven by ACTIVE configs plus installed descriptors; a run state whose
last run is too old is ``stale`` (an injected clock moves time).
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import UTC, datetime, timedelta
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
    gateway_body,
    seeded_policies,
)
from neurosphere_api.admin.sources.coverage import CoveragePlane
from neurosphere_api.admin.sources.coverage.models import MAX_ENTRIES
from neurosphere_api.admin.sources.coverage.service import (
    DESCRIPTOR_GROUP,
    NOT_INSTALLED,
    NOT_REPORTING,
    CoverageConfig,
    allowed_age,
    discover_descriptors,
    installed_descriptors,
)
from neurosphere_api.runtime import CompositionOverrides
from neurosphere_api.runtime.builders import AUDIT_REPOSITORY, BuildContext, BuilderSpec
from neurosphere_api.runtime.builders import authz as authz_builder
from neurosphere_api.runtime.builders import estate as builder
from neurosphere_core.admin import InMemoryAdminConfigRepository
from neurosphere_core.admin.estate import (
    ConnectorStatus,
    InMemoryConnectorLeaseStore,
    InMemoryConnectorStatusRepository,
)
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.revocation import InMemoryRevocationStore
from neurosphere_core.errors import DependencyTransientError
from runtime_api.runtime_helpers import (  # pyright: ignore[reportMissingImports]
    Composed,
    compose,
    composed_principal_id,
)

PATH = "/api/v1/admin/sources/coverage"
NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
CUSTOMER = "contoso"
#: Built kinds leave this set (entra_identity: PRP-118, purview: PRP-120,
#: unity_catalog: PRP-121, m365_copilot: PRP-122, github_copilot: PRP-123,
#: anthropic_claude: PRP-125, entra_shadow_ai: PRP-126, github_issues: PRP-133); they list as
#: not_configured.
BUILT = {
    "anthropic_claude",
    "entra_identity",
    "entra_shadow_ai",
    "github_copilot",
    "github_issues",
    "m365_copilot",
    "purview",
    "unity_catalog",
}
SCAFFOLDS = {
    "cursor",
    "openai_enterprise",
}


@pytest.fixture(autouse=True)
def _auth(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_env(monkeypatch)


class World:
    def __init__(
        self,
        composed: Composed,
        statuses: InMemoryConnectorStatusRepository,
        configs: InMemoryAdminConfigRepository,
    ) -> None:
        self.composed = composed
        self.statuses = statuses
        self.configs = configs
        self.now = NOW

    def get(self, who: str = CUSTOMER_ADMIN, **params: str) -> Any:
        return self.composed.client().get(PATH, headers=self.composed.auth(who), params=params)

    def items(self, **params: str) -> list[dict[str, Any]]:
        response = self.get(**params)
        assert response.status_code == 200, response.text
        return response.json()["items"]

    def row(self, kind: str, **params: str) -> dict[str, Any]:
        return next(i for i in self.items(**params) if i["connector_kind"] == kind)

    def plane(self, **changes: Any) -> None:
        """Replace fields of the installed plane (a clock, a descriptor loader)."""
        current = self.composed.app.state.estate_coverage
        if current is None:  # the component is disabled
            return
        self.composed.app.state.estate_coverage = dataclasses.replace(current, **changes)

    def clock_at(self, moment: datetime) -> None:
        self.now = moment
        self.plane(clock=lambda: self.now)

    def add_config(
        self,
        config_id: str = "oai-main",
        kind: str = "openai_enterprise",
        *,
        enabled: bool = True,
        customer: str = CUSTOMER,
        **settings: Any,
    ) -> Any:
        body = gateway_body(
            connector_id=config_id,
            connector_kind=kind,
            enabled=enabled,
            settings=settings,
            domain_ids=[f"commercial:{customer}:neurosphere:domain:finance"],
        )
        return asyncio.run(
            self.configs.create(
                customer,
                "connector_config",
                config_id,
                body,
                updated_by=str(composed_principal_id(CUSTOMER_ADMIN)).replace(CUSTOMER, customer),
            )
        )

    def retire(self, config_id: str) -> None:
        doc = asyncio.run(self.configs.get(CUSTOMER, "connector_config", config_id))
        asyncio.run(
            self.configs.retire(
                CUSTOMER,
                "connector_config",
                config_id,
                if_match=doc.etag.root if doc is not None else "",
                updated_by=str(composed_principal_id(CUSTOMER_ADMIN)),
            )
        )

    def put(self, status: ConnectorStatus) -> None:
        asyncio.run(self.statuses.save_static(status))


def build(**backends: object) -> World:
    clock = FakeClock()
    statuses = InMemoryConnectorStatusRepository(InMemoryConnectorLeaseStore())
    configs = InMemoryAdminConfigRepository(cloud="commercial")  # type: ignore[arg-type]
    overrides = CompositionOverrides(
        authenticator=make_validator(clock),
        policy_repository=seeded_policies(),
        revocation_store=InMemoryRevocationStore(clock=clock),
        clock=clock,
        backends={
            "estate_status_repository": statuses,
            "admin_config_repository": configs,
            **backends,
        },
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
    world = World(compose(overrides, builders=chain, clock=clock), statuses, configs)
    world.clock_at(NOW)
    return world


def stored(
    config_id: str = "oai-main", kind: str = "openai_enterprise", **over: Any
) -> ConnectorStatus:
    body: dict[str, Any] = {
        "customer_id": CUSTOMER,
        "cloud": "commercial",
        "config_id": config_id,
        "connector_kind": kind,
        "display_name": "M365 Copilot",
        "state": "healthy",
        "verification_file": "docs/connectors/verification/github-copilot.md",
        "updated_at": NOW,
        "last_run_at": NOW,
        "last_success_at": NOW,
    }
    body.update(over)
    return ConnectorStatus(**body)


def test_the_component_is_ok_with_stores() -> None:
    assert build().composed.registry.get("admin_coverage").state == "ok"


def test_a_bad_override_disables_the_component_and_the_route_answers_503() -> None:
    world = build(estate_status_repository=object())
    assert world.composed.registry.get("admin_coverage").state == "disabled"
    response = world.get()
    assert response.status_code == 503
    assert response.json()["reason"] == "admin_coverage_unconfigured"


def test_every_installed_descriptor_without_a_config_is_listed_as_not_built() -> None:
    body = build().get().json()
    kinds = [item["connector_kind"] for item in body["items"]]
    assert SCAFFOLDS | BUILT <= set(kinds)
    assert kinds == sorted(kinds)
    assert body["truncated"] is False
    for item in body["items"]:
        assert item["config_id"] is None
        if item["connector_kind"] in BUILT:
            assert item["state"] == "not_configured"
            continue
        assert item["state"] == "not_built"
        assert item["not_built_reason"]
        assert item["coverage_expected"] is None and item["coverage_answered"] is None
        assert item["freshness_lag_ms"] is None
        assert item["last_run_at"] is None and item["last_success_at"] is None
        assert item["verification_file"].startswith("docs/connectors/verification/")


def test_a_built_descriptor_without_a_config_is_not_configured() -> None:
    world = build()
    cursor = installed_descriptors()["cursor"]
    built = dataclasses.replace(cursor, status="built", not_built_reason=None)
    world.plane(descriptors=lambda: {"cursor": built})
    row = world.items()[0]
    assert (row["connector_kind"], row["state"], row["not_built_reason"]) == (
        "cursor",
        "not_configured",
        None,
    )


def test_an_active_config_with_a_status_shows_the_status_and_unknown_stays_null() -> None:
    world = build()
    world.add_config()
    world.put(
        stored(
            state="degraded",
            reason="partial_coverage",
            coverage_expected=4,
            coverage_answered=None,
            freshness_lag_ms=None,
            resume_watermark=NOW,
        )
    )
    rows = [i for i in world.items() if i["connector_kind"] == "openai_enterprise"]
    assert len(rows) == 1
    row = rows[0]
    assert (row["config_id"], row["state"], row["reason"]) == (
        "oai-main",
        "degraded",
        "partial_coverage",
    )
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


def test_an_active_config_the_worker_never_ran_is_awaiting_first_run() -> None:
    world = build()
    world.add_config()
    row = world.row("openai_enterprise")
    assert (row["config_id"], row["state"]) == ("oai-main", "awaiting_first_run")
    assert row["coverage_expected"] is None and row["last_run_at"] is None


def test_a_disabled_config_is_disabled_and_keeps_last_run_and_success() -> None:
    world = build()
    world.add_config(enabled=False)
    world.put(stored(coverage_expected=4, coverage_answered=4, freshness_lag_ms=5))
    row = world.row("openai_enterprise")
    assert row["state"] == "disabled"
    assert row["last_run_at"] == "2026-12-14T10:00:00Z"
    assert row["last_success_at"] == "2026-12-14T10:00:00Z"
    assert row["coverage_expected"] is None and row["freshness_lag_ms"] is None
    world.clock_at(NOW + timedelta(days=3))
    assert world.row("openai_enterprise")["state"] == "disabled"  # never stale


def test_a_retired_config_drops_its_status_row() -> None:
    world = build()
    world.add_config()
    world.put(stored())
    assert world.row("openai_enterprise")["state"] == "healthy"
    world.retire("oai-main")
    row = world.row("openai_enterprise")
    assert row["config_id"] is None and row["state"] == "not_built"
    assert all(i["config_id"] != "oai-main" for i in world.items())


def test_a_status_with_no_config_at_all_is_not_listed() -> None:
    world = build()
    world.put(stored(config_id="orphan-1", kind="cursor", display_name="Cursor"))
    assert all(i["config_id"] != "orphan-1" for i in world.items())


def test_a_config_of_a_kind_with_no_installed_descriptor_is_still_listed() -> None:
    world = build()
    world.add_config("generic-1", "generic")
    row = world.row("generic")
    assert (row["config_id"], row["state"], row["reason"]) == (
        "generic-1",
        "awaiting_first_run",
        NOT_INSTALLED,
    )
    world.put(
        stored(config_id="generic-1", kind="generic", display_name="Generic", state="failing")
    )
    row = world.row("generic")
    assert (row["state"], row["reason"]) == ("failing", NOT_INSTALLED)


def test_the_shipped_kinds_and_otel_are_never_listed() -> None:
    world = build()
    for number, kind in enumerate(
        ("gateway_poll", "foundry_discovery", "billing_export", "azure_monitor_ai", "otel")
    ):
        world.add_config(f"shipped-{number}", kind)
        world.put(stored(config_id=f"shipped-{number}", kind=kind))
    kinds = {i["connector_kind"] for i in world.items()}
    assert kinds.isdisjoint(
        {"gateway_poll", "foundry_discovery", "billing_export", "azure_monitor_ai", "otel"}
    )


def test_a_dead_worker_turns_healthy_into_stale() -> None:
    world = build()
    world.add_config()
    world.put(stored(last_run_at=NOW, state="healthy"))
    world.clock_at(NOW + timedelta(minutes=30))
    assert world.row("openai_enterprise")["state"] == "healthy"
    world.clock_at(NOW + timedelta(hours=4))  # default interval 3600 s: allowed 3 h
    row = world.row("openai_enterprise")
    assert (row["state"], row["reason"]) == ("stale", NOT_REPORTING)
    assert row["last_success_at"] == "2026-12-14T10:00:00Z"


@pytest.mark.parametrize("state", ["healthy", "degraded", "rate_limited", "failing"])
def test_every_run_state_goes_stale(state: str) -> None:
    world = build()
    world.add_config()
    world.put(stored(state=state, reason=None if state == "healthy" else "upstream_error"))
    world.clock_at(NOW + timedelta(days=2))
    assert world.row("openai_enterprise")["state"] == "stale"


def test_static_states_never_go_stale() -> None:
    world = build()
    world.add_config()
    world.put(stored(state="not_built", last_run_at=None, last_success_at=None, reason="x"))
    world.clock_at(NOW + timedelta(days=30))
    assert world.row("openai_enterprise")["state"] == "not_built"
    world.put(stored(state="idle", last_run_at=None, last_success_at=None, reason="y"))
    assert world.row("openai_enterprise")["state"] == "idle"


def test_the_allowed_age_is_three_intervals_but_never_under_two_hours() -> None:
    descriptor = installed_descriptors()["openai_enterprise"]
    assert (descriptor.default_interval_seconds, descriptor.min_interval_seconds) == (3600, 300)
    config = CoverageConfig("c", "openai_enterprise", True, None)
    assert allowed_age(config, descriptor) == timedelta(hours=3)
    short = CoverageConfig("c", "openai_enterprise", True, 300)
    assert allowed_age(short, descriptor) == timedelta(hours=2)  # the floor
    below_min = CoverageConfig("c", "openai_enterprise", True, 10)
    assert allowed_age(below_min, descriptor) == timedelta(hours=2)
    long = CoverageConfig("c", "openai_enterprise", True, 4 * 3600)
    assert allowed_age(long, descriptor) == timedelta(hours=12)
    assert allowed_age(config, None) == timedelta(hours=3)


def test_a_configured_interval_moves_the_staleness_boundary() -> None:
    world = build()
    world.add_config(interval_seconds=300)
    world.put(stored())
    world.clock_at(NOW + timedelta(hours=1, minutes=59))
    assert world.row("openai_enterprise")["state"] == "healthy"
    world.clock_at(NOW + timedelta(hours=2, minutes=1))
    assert world.row("openai_enterprise")["state"] == "stale"


def test_wrong_customer_configs_and_statuses_never_appear() -> None:
    world = build()
    world.add_config("other-cfg", "cursor", customer="fabrikam")
    other = stored(config_id="other-cfg", kind="cursor", display_name="Cursor").model_copy(
        update={"customer_id": "fabrikam"}
    )
    asyncio.run(world.statuses.save_static(other))
    for params in ({}, {"customer_id": "fabrikam"}):
        assert all(i["config_id"] != "other-cfg" for i in world.items(**params))
    assert world.row("cursor")["state"] == "not_built"


def test_the_response_never_carries_the_watermark_or_lease_data() -> None:
    world = build()
    world.add_config()
    world.put(stored(resume_watermark=NOW))
    text = world.get().text
    assert "watermark" not in text
    assert "lease" not in text and "holder" not in text and "etag" not in text.lower()
    json.loads(text)


def test_the_answer_is_bounded() -> None:
    world = build()
    for number in range(MAX_ENTRIES + 20):
        world.add_config(f"cfg-{number:04d}", "cursor")
    body = world.get().json()
    assert len(body["items"]) == MAX_ENTRIES
    assert body["truncated"] is True


def test_roles_below_customer_control_are_denied() -> None:
    world = build()
    assert world.get(ANALYST).status_code == 403
    denied = world.get(DOMAIN_ADMIN)
    assert denied.status_code == 403
    assert denied.json()["reason"] == "customer_scope_required"
    assert world.composed.client().get(PATH).status_code == 401


def test_an_unavailable_status_store_is_a_503_with_a_reason_code() -> None:
    class Down(InMemoryConnectorStatusRepository):
        async def list(self, customer_id: str, *, limit: int = 200) -> Any:
            raise DependencyTransientError("down", reason="estate_store_unavailable")

    world = build(estate_status_repository=Down(InMemoryConnectorLeaseStore()))
    response = world.get()
    assert response.status_code == 503
    assert response.json()["reason"] == "estate_store_unavailable"


def test_an_unavailable_config_store_is_a_503_not_a_statuses_only_answer() -> None:
    async def down(customer_id: str) -> Any:
        raise DependencyTransientError("down", reason="connector_config_store_unavailable")

    world = build(estate_config_lister=down)
    world.put(stored())
    response = world.get()
    assert response.status_code == 503
    assert response.json()["reason"] == "connector_config_store_unavailable"

    async def broken(customer_id: str) -> Any:
        raise RuntimeError("SECRET-BACKEND-TEXT")

    world = build(estate_config_lister=broken)
    response = world.get()
    assert response.status_code == 503
    assert response.json()["reason"] == "connector_config_store_unavailable"
    assert "SECRET-BACKEND-TEXT" not in response.text


def test_a_broken_connector_package_is_skipped_not_fatal() -> None:
    good = installed_descriptors()["cursor"]
    entries = [
        EntryPoint("broken", "no_such_connector_module:DESCRIPTOR", DESCRIPTOR_GROUP),
        EntryPoint("wrong_type", "os:sep", DESCRIPTOR_GROUP),
        EntryPoint("anthropic_claude", "neurosphere_connector_cursor:DESCRIPTOR", DESCRIPTOR_GROUP),
        EntryPoint("cursor", "neurosphere_connector_cursor:DESCRIPTOR", DESCRIPTOR_GROUP),
    ]
    found = discover_descriptors(entries)
    assert dict(found) == {"cursor": good}

    world = build()
    world.plane(descriptors=lambda: found)
    assert [i["connector_kind"] for i in world.items()] == ["cursor"]


def test_the_plane_type() -> None:
    assert isinstance(build().composed.app.state.estate_coverage, CoveragePlane)


def test_a_run_state_with_no_run_time_is_stale() -> None:
    world = build()
    world.add_config()
    world.put(stored(last_run_at=None, state="healthy"))
    assert world.row("openai_enterprise")["state"] == "stale"
