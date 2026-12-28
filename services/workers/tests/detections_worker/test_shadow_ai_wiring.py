"""PRP-126 item 6: usage reports -> shadow-AI rule -> ``DetectionRunner`` -> store -> API.

In process: the in-memory usage repository the connector runner writes through, the in-memory
catalog for alias resolution, the in-memory recommendation store and the recommendations route
(PRP-61 scopes it). Proves one finding per unsanctioned application, idempotent re-runs, scope
through the route and the role's enable switch. It does NOT prove a Cosmos store or a live Graph
read (OPEN, PRP-136).
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import authz.authz_helpers as helpers  # pyright: ignore[reportMissingImports]
import pytest
from neurosphere_api.recommendations import PREFIX
from neurosphere_contracts.estate.v1.usage_report import UsageReport
from neurosphere_core.admin.estate.memory import (
    InMemoryConnectorLeaseStore,
    InMemoryUsageReportRepository,
)
from neurosphere_core.auth.scope import Role
from neurosphere_core.detections.shadow_ai import (
    CatalogAppMatch,
    ShadowAiSettings,
    build_shadow_ai_rule,
    feature_for,
    report_id,
)
from neurosphere_core.recommendations import InMemoryRecommendationStore
from neurosphere_workers.detections.role import DetectionRunner, validate
from neurosphere_workers.detections.settings import DetectionSettings
from neurosphere_workers.runtime.roles import RoleConfigError

from .support import DOMAIN, OTHER_DOMAIN

ALICE, BOB = helpers.ALICE, helpers.BOB
NOW = datetime.now(UTC).replace(microsecond=0)
_NS = uuid.UUID(int=12603)
APP_A = str(uuid.uuid5(_NS, "a"))
APP_B = str(uuid.uuid5(_NS, "b"))


def _report(key: str, app_id: str, day: date, sign_ins: float = 12) -> UsageReport:
    def metric(name: str, value: float) -> dict[str, Any]:
        return {"metric": name, "feature": feature_for(app_id), "value": value, "unit": "count"}

    return UsageReport.model_validate(
        {
            "schema_version": "1.0.0",
            "report_id": report_id(key, day),
            "cloud": "commercial",
            "customer_id": "contoso",
            "domain_id": DOMAIN,
            "source_system": "other",
            "connector_id": "esa-a",
            "period_start": f"{day:%Y-%m-%d}T00:00:00Z",
            "period_end": f"{day:%Y-%m-%d}T23:59:59Z",
            "granularity": "day",
            "metrics": [
                metric("active_users", 6),
                metric("sign_ins", sign_ins),
                metric("consent_grants_admin", 0),
                metric("consent_grants_user", 6),
            ],
            "per_user_available": False,
            "collected_at": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    )


async def _usage(*reports: UsageReport) -> InMemoryUsageReportRepository:
    leases = InMemoryConnectorLeaseStore()
    repo = InMemoryUsageReportRepository(leases)
    lease = await leases.acquire("contoso", "esa-a", "runner-1", now=NOW, ttl=timedelta(hours=1))
    assert lease is not None
    for r in reports:
        await repo.put(r, lease=lease, now=NOW)
    return repo


class Aliases:
    """Catalog stand-in: application B is a catalog entity's external id (sanctioned)."""

    async def resolve_alias(self, scope: Any, key: Any) -> str | None:
        del scope
        if key.alias_kind == "external_id" and key.alias_value == APP_B:
            return "commercial:contoso:entra:application:b"
        return None

    async def get_entity(self, scope: Any, entity_id: str) -> Any:
        del scope, entity_id
        return SimpleNamespace(lifecycle_status="active")


async def _scope() -> str:
    return "worker-scope"


async def _tick(store: InMemoryRecommendationStore, usage: Any, approved: str = "") -> Any:
    settings = ShadowAiSettings(enabled=True, approved_apps=approved or None)
    rule = build_shadow_ai_rule(
        settings,
        cloud="commercial",
        customer_id="contoso",
        domain_id=DOMAIN,
        usage=usage,
        catalog=Aliases(),
        scope_provider=_scope,
    )
    return await DetectionRunner(
        rules=[rule],
        store=store,
        cloud="commercial",
        customer_id="contoso",
        domain_id=DOMAIN,
        interval_seconds=3600.0,
        clock=lambda: NOW,
    ).tick()


@pytest.fixture(name="h")
async def harness_() -> Any:
    store = InMemoryRecommendationStore()
    day = NOW.date() - timedelta(days=1)
    usage = await _usage(_report("app-a", APP_A, day), _report("app-b", APP_B, day))
    summary = await _tick(store, usage)
    assert summary.stored == 1  # app-b is sanctioned through the catalog alias
    again = await _tick(store, usage)
    assert again.stored == 1  # the same id is re-put: no duplicate
    h = helpers.harness(
        helpers.policy(ALICE, helpers.role(Role.VIEWER, DOMAIN), memberships=(DOMAIN,)),
        helpers.policy(BOB, helpers.role(Role.VIEWER, OTHER_DOMAIN), memberships=(OTHER_DOMAIN,)),
        routers={},
    )
    h.app.state.recommendation_store = store
    return h


def _get(h: Any, who: str, domain: str, **params: str) -> Any:
    return h.client.get(f"{PREFIX}/domains/{domain}", params=params, headers=h.auth(who))


def test_the_domain_lists_one_shadow_ai_finding(h: Any) -> None:
    response = _get(h, ALICE, DOMAIN, kind="shadow_ai_finding")
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 1
    item = items[0]
    assert item["kind"] == "shadow_ai_finding"
    assert item["advisory"] is True and item["method"] == "rule"
    assert "score" not in item or item["score"] is None
    assert item["subject_ids"] == ["commercial:contoso:entra:ai_application:app-a"]
    assert item["generator"]["generator_id"] == "detect.shadow_ai_identity"
    assert "source:cloud_app_discovery=not_collected" in item["evidence_ids"]
    assert item["coverage"]["method"] == "partial"
    text = response.text
    assert ":person:" not in text and "@" not in text and APP_A not in text


def test_another_domain_never_sees_the_findings(h: Any) -> None:
    assert _get(h, BOB, DOMAIN, kind="shadow_ai_finding").status_code == 403
    other = _get(h, BOB, OTHER_DOMAIN, kind="shadow_ai_finding")
    assert other.status_code == 200 and other.json()["items"] == []


async def test_new_counts_update_the_same_finding(h: Any) -> None:
    usage = await _usage(
        _report("app-a", APP_A, NOW.date() - timedelta(days=1)),
        _report("app-a", APP_A, NOW.date(), sign_ins=30),
    )
    await _tick(h.app.state.recommendation_store, usage)
    items = _get(h, ALICE, DOMAIN, kind="shadow_ai_finding").json()["items"]
    assert len(items) == 1
    assert "sign_ins:42" in items[0]["evidence_ids"]


async def test_an_approved_application_produces_nothing() -> None:
    store = InMemoryRecommendationStore()
    usage = await _usage(_report("app-a", APP_A, NOW.date() - timedelta(days=1)))
    summary = await _tick(store, usage, approved=APP_A)
    assert summary.stored == 0


def test_the_role_accepts_shadow_ai_as_its_only_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    from neurosphere_core.cloud.profile import CloudName

    monkeypatch.setenv("NS_WORKER_DETECT_ENABLED", "true")
    monkeypatch.setenv("NS_WORKER_DETECT_DOMAIN_ID", DOMAIN)
    for key in ("FOUNDRY_ACCOUNTS", "SUBSCRIPTIONS", "REQUIRED_APIM_FRAGMENTS", "OVER_PRIVILEGE"):
        monkeypatch.delenv(f"NS_WORKER_DETECT_{key}", raising=False)
    monkeypatch.delenv("NS_WORKER_DETECT_SHADOW_AI_ENABLED", raising=False)
    with pytest.raises(RoleConfigError):
        validate(DetectionSettings(), CloudName.COMMERCIAL)
    monkeypatch.setenv("NS_WORKER_DETECT_SHADOW_AI_ENABLED", "true")
    assert validate(DetectionSettings(), CloudName.COMMERCIAL).accounts == ()


async def test_a_catalog_failure_keeps_the_finding() -> None:
    class Broken:
        async def cataloged(self, app_ids: Any) -> CatalogAppMatch:
            del app_ids
            return CatalogAppMatch(ok=False, reason="catalog_read_failed")

    from neurosphere_core.detections.shadow_ai import (
        SanctionedResolver,
        ShadowAiIdentityRule,
        UsageReportObservationReader,
    )

    usage = await _usage(_report("app-b", APP_B, NOW.date() - timedelta(days=1)))
    rule = ShadowAiIdentityRule(
        cloud="commercial",
        customer_id="contoso",
        reader=UsageReportObservationReader(usage, customer_id="contoso", cloud="commercial"),
        resolver=SanctionedResolver([], Broken()),
        domain_id=DOMAIN,
    )
    result = await rule.evaluate()
    assert len(result.findings) == 1
    assert "catalog_check:unavailable" in result.findings[0].evidence
