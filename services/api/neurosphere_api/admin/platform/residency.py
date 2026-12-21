"""Residency report route, mounted at ``/api/v1/admin/platform/residency`` (PRP-83).

| Method | Path | Notes                                                                 |
|--------|------|-----------------------------------------------------------------------|
| GET    | ``""`` | approved regions and each domain's ``within_policy``; read only      |

Needs customer-level ``config.manage``; the permission check runs (as the ``Platform``
dependency) before any store is read. Nothing is changed and nothing is audited as a mutation.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from neurosphere_api.admin.platform.deps import Platform


class _View(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DomainResidencyView(_View):
    domain_id: str
    residency_region: str
    within_policy: Literal["true", "false", "unknown"]


class ContentStoreResidencyView(_View):
    storage_account: str
    #: ``None`` when the capture setting declares no region (never guessed).
    region: str | None
    within_policy: Literal["true", "false", "unknown"]


class ResidencyReportView(_View):
    policy: Literal["enforced", "unset"]
    approved_regions: list[str]
    invalid_entries: int
    domains: list[DomainResidencyView]
    content_store: ContentStoreResidencyView | None


def build_router() -> APIRouter:
    router = APIRouter(tags=["admin-platform-residency"])

    @router.get("", response_model=ResidencyReportView)
    async def residency_report(platform: Platform) -> ResidencyReportView:
        report = await platform.admin.domains.residency_report(platform.customer_id)
        store = report.content_store
        return ResidencyReportView(
            policy=report.policy,
            approved_regions=list(report.approved_regions),
            invalid_entries=report.invalid_entries,
            domains=[
                DomainResidencyView(
                    domain_id=d.domain_id,
                    residency_region=d.residency_region,
                    within_policy=d.within_policy,
                )
                for d in report.domains
            ],
            content_store=None
            if store is None
            else ContentStoreResidencyView(
                storage_account=store.storage_account,
                region=store.region,
                within_policy=store.within_policy,
            ),
        )

    return router
