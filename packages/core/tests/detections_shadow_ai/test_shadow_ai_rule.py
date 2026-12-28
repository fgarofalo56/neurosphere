"""PRP-126 item 6: the shadow-AI identity rule over decoded usage reports.

Findings per application, sanctioned and catalog resolution, idempotent ids, scope domain,
coverage honesty and the "no person identifier" rule. In memory; no store, no network.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from neurosphere_contracts.estate.v1.usage_report import UsageReport
from neurosphere_core.detections import CoverageStatus, finding_to_recommendation
from neurosphere_core.detections.shadow_ai import (
    KIND_SHADOW_AI_FINDING,
    RULE_SHADOW_AI_IDENTITY,
    CatalogAppMatch,
    SanctionedResolver,
    ShadowAiIdentityRule,
    UsageReportObservationReader,
    decode_report,
    feature_for,
    report_id,
)

NOW = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
DOMAIN = "commercial:acme:neurosphere:domain:d1"
GOV_DOMAIN = "government:acme:neurosphere:domain:d1"
_NS = uuid.UUID(int=12601)


def guid(name: str) -> str:
    return str(uuid.uuid5(_NS, name))


APP_A = guid("app-a")
APP_B = guid("app-b")


def _metric(name: str, app_id: str, value: float | None, below: int | None = None) -> Any:
    return {
        "metric": name,
        "feature": feature_for(app_id),
        "value": value,
        "unit": "count",
        "currency": None,
        "suppressed_below": below,
    }


def report(
    key: str,
    app_id: str,
    day: date,
    *,
    users: float | None = 6,
    users_below: int | None = None,
    sign_ins: float | None = 12,
    admin: float | None = 1,
    user: float | None = 6,
    domain: str = DOMAIN,
    collected: datetime = NOW,
) -> UsageReport:
    cloud, customer = domain.split(":")[:2]
    return UsageReport.model_validate(
        {
            "schema_version": "1.0.0",
            "report_id": report_id(key, day),
            "cloud": cloud,
            "customer_id": customer,
            "domain_id": domain,
            "source_system": "other",
            "connector_id": "esa-a",
            "period_start": f"{day:%Y-%m-%d}T00:00:00Z",
            "period_end": f"{day:%Y-%m-%d}T23:59:59Z",
            "granularity": "day",
            "metrics": [
                _metric("active_users", app_id, users, users_below),
                _metric("sign_ins", app_id, sign_ins),
                _metric("consent_grants_admin", app_id, admin),
                _metric("consent_grants_user", app_id, user),
            ],
            "per_user_available": False,
            "collected_at": collected.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    )


class Repo:
    def __init__(self, reports: Sequence[UsageReport] = (), *, fail: bool = False) -> None:
        self.reports = list(reports)
        self.fail = fail

    async def list(
        self,
        customer_id: str,
        *,
        limit: int = 200,
        report_id_prefix: str | None = None,
        period_from: datetime | None = None,
    ) -> Sequence[UsageReport]:
        if self.fail:
            raise RuntimeError("store down")
        rows = sorted(
            (
                r
                for r in self.reports
                if r.customer_id.root == customer_id
                and r.report_id.root.startswith(report_id_prefix or "")
            ),
            key=lambda r: r.report_id.root,
        )
        return rows[:limit]


class Catalog:
    def __init__(self, matched: set[str] | None = None, *, ok: bool = True) -> None:
        self.matched = matched or set()
        self.ok = ok
        self.asked: list[list[str]] = []

    async def cataloged(self, app_ids: Sequence[str]) -> CatalogAppMatch:
        self.asked.append(list(app_ids))
        if not self.ok:
            return CatalogAppMatch(ok=False, reason="catalog_read_failed")
        return CatalogAppMatch(matched=frozenset(a for a in app_ids if a in self.matched))


def rule(
    reports: Sequence[UsageReport],
    *,
    approved: Sequence[str] = (),
    catalog: Catalog | None = None,
    cloud: str = "commercial",
    fail: bool = False,
) -> ShadowAiIdentityRule:
    return ShadowAiIdentityRule(
        cloud=cloud,
        customer_id="acme",
        reader=UsageReportObservationReader(
            Repo(reports, fail=fail), customer_id="acme", cloud=cloud, clock=lambda: NOW
        ),
        resolver=SanctionedResolver(approved, catalog if catalog is not None else Catalog()),
        domain_id=DOMAIN if cloud == "commercial" else GOV_DOMAIN,
    )


D1, D2, D3 = date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 18)


def tokens(finding: Any) -> dict[str, str]:
    return dict(t.split(":", 1) for t in finding.evidence)


async def test_one_finding_per_unsanctioned_application_with_counts_and_window() -> None:
    result = await rule(
        [
            report("app-a", APP_A, D1, users=6, sign_ins=10),
            report("app-a", APP_A, D3, users=8, sign_ins=20, admin=2, user=7),
            report("app-b", APP_B, D2),
        ]
    ).evaluate()
    assert result.coverage is CoverageStatus.PARTIAL  # cloud-app discovery is never collected
    assert [f.subject_id for f in result.findings] == [
        "commercial:acme:entra:ai_application:app-a",
        "commercial:acme:entra:ai_application:app-b",
    ]
    a = result.findings[0]
    assert a.kind == KIND_SHADOW_AI_FINDING
    assert a.rule_id == RULE_SHADOW_AI_IDENTITY
    assert a.coverage == "partial"
    assert a.domain_id == DOMAIN
    t = tokens(a)
    assert t["window"] == "20261216-20261218"
    assert t["first_seen"] == "20261216"
    assert t["last_seen"] == "20261218"
    assert t["sign_ins"] == "30"
    assert t["peak_daily_users"] == "8"
    assert t["consent_admin"] == "2"
    assert t["consent_user"] == "7"
    assert t["basis"] == "sign_ins_to_listed_application"
    assert "source:identity_sign_ins=collected" in a.evidence
    assert "source:consent_grants=collected" in a.evidence
    assert "source:cloud_app_discovery=not_collected" in a.evidence
    assert result.sources["cloud_app_discovery"] == "not_collected"


async def test_a_small_group_is_only_a_bucket() -> None:
    result = await rule(
        [report("app-a", APP_A, D1, users=None, users_below=5, sign_ins=None, user=None)]
    ).evaluate()
    t = tokens(result.findings[0])
    assert t["peak_daily_users"] == "lt5"
    assert t["sign_ins"] == "unknown"
    assert t["suppressed_days"] == "1"
    assert t["consent_user"] == "unknown"


async def test_no_person_identifier_is_in_the_recommendation() -> None:
    result = await rule([report("app-a", APP_A, D1)]).evaluate()
    rec = finding_to_recommendation(
        result.findings[0],
        cloud="commercial",
        customer_id="acme",
        domain_id=DOMAIN,
        now=NOW,
        interval_seconds=3600,
    )
    text = rec.model_dump_json()
    assert rec.kind == "shadow_ai_finding"
    assert rec.advisory is True
    assert rec.score is None
    assert rec.method == "rule"
    assert ":person:" not in text and "psn_" not in text
    assert not re.search(r"@", text)
    # The application id itself never appears either: only its known-list key.
    assert APP_A not in text


async def test_unchanged_data_gives_the_same_id_and_new_counts_update_it() -> None:
    first = (await rule([report("app-a", APP_A, D1, sign_ins=10)]).evaluate()).findings[0]
    again = (await rule([report("app-a", APP_A, D1, sign_ins=10)]).evaluate()).findings[0]
    more = (
        await rule(
            [report("app-a", APP_A, D1, sign_ins=10), report("app-a", APP_A, D3, sign_ins=5)]
        ).evaluate()
    ).findings[0]

    def rec_id(f: Any) -> str:
        rec = finding_to_recommendation(
            f,
            cloud="commercial",
            customer_id="acme",
            domain_id=DOMAIN,
            now=NOW,
            interval_seconds=3600,
        )
        return rec.recommendation_id.root

    assert rec_id(first) == rec_id(again) == rec_id(more)
    assert first.evidence == again.evidence
    assert tokens(more)["sign_ins"] == "15"
    assert tokens(more)["last_seen"] == "20261218"


async def test_an_approved_application_never_produces_a_finding() -> None:
    reports = [report("app-a", APP_A, D1), report("app-b", APP_B, D1)]
    result = await rule(reports, approved=[APP_A.upper()]).evaluate()
    assert [tokens(f)["app"] for f in result.findings] == ["app-b"]
    assert result.skipped_by_reason["sanctioned"] == 1
    # Removed from the approved list: the next run finds it again.
    again = await rule(reports, approved=[]).evaluate()
    assert sorted(tokens(f)["app"] for f in again.findings) == ["app-a", "app-b"]


async def test_a_catalog_alias_match_is_sanctioned() -> None:
    catalog = Catalog({APP_B})
    result = await rule(
        [report("app-a", APP_A, D1), report("app-b", APP_B, D1)], catalog=catalog
    ).evaluate()
    assert [tokens(f)["app"] for f in result.findings] == ["app-a"]
    assert catalog.asked == [[APP_A, APP_B]]


async def test_a_failed_catalog_read_is_never_sanctioned() -> None:
    result = await rule([report("app-a", APP_A, D1)], catalog=Catalog(ok=False)).evaluate()
    assert len(result.findings) == 1
    assert "catalog_check:unavailable" in result.findings[0].evidence
    assert result.reason == "catalog_read_failed"


async def test_no_reports_means_not_collected_and_no_estimate() -> None:
    result = await rule([]).evaluate()
    assert result.findings == ()
    assert result.coverage is CoverageStatus.NOT_EVALUATED
    assert result.reason == "identity_source_not_collected"
    assert result.sources["identity_sign_ins"] == "not_collected"


async def test_a_failed_read_is_unknown_not_clean() -> None:
    result = await rule([report("app-a", APP_A, D1)], fail=True).evaluate()
    assert result.findings == ()
    assert result.coverage is CoverageStatus.UNKNOWN
    assert result.reason == "usage_read_failed"


async def test_an_absent_source_contributes_nothing_and_says_so() -> None:
    only_sign_ins = report("app-a", APP_A, D1, admin=None, user=None)
    result = await rule([only_sign_ins]).evaluate()
    assert "source:consent_grants=not_collected" in result.findings[0].evidence
    assert tokens(result.findings[0])["consent_admin"] == "unknown"
    nothing = report("app-a", APP_A, D1, users=None, sign_ins=None, admin=None, user=None)
    result = await rule([nothing]).evaluate()
    assert result.findings == ()
    assert result.sources["identity_sign_ins"] == "not_collected"


async def test_zero_activity_is_no_finding() -> None:
    result = await rule(
        [report("app-a", APP_A, D1, users=0, sign_ins=0, admin=0, user=0)]
    ).evaluate()
    assert result.findings == ()
    assert result.skipped_by_reason["not_seen_in_window"] == 1


async def test_consent_alone_is_a_finding_without_seen_days() -> None:
    result = await rule([report("app-a", APP_A, D1, users=0, sign_ins=0, admin=1)]).evaluate()
    t = tokens(result.findings[0])
    assert t["first_seen"] == "unknown"
    assert t["consent_admin"] == "1"


async def test_another_cloud_and_old_reports_are_not_read() -> None:
    gov = report("app-a", APP_A, D1, domain=GOV_DOMAIN)
    old = report("app-b", APP_B, NOW.date() - timedelta(days=45))
    result = await rule([gov, old]).evaluate()
    assert result.findings == ()
    gov_result = await rule([gov], cloud="government").evaluate()
    assert gov_result.findings[0].subject_id.startswith("government:acme:")


async def test_a_full_page_is_truncated_and_partial() -> None:
    reports = [report("app-a", APP_A, D1)] + [
        report(f"x{n}", guid(f"x{n}"), D1) for n in range(510)
    ]
    result = await rule(reports).evaluate()
    assert result.truncated is True
    assert result.coverage is CoverageStatus.PARTIAL


def test_decode_ignores_other_reports() -> None:
    other = report("app-a", APP_A, D1).model_copy(update={"source_system": "m365_copilot"})
    assert decode_report(other) is None
