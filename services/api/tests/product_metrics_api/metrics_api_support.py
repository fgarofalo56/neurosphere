"""Harness for the PRP-134 product metrics route tests: the factory app (every registered
router), the PRP-06 dev-issuer authz harness, an in-memory usage store, a stub matcher and an
in-memory policy admin repository for the principal count. Synthetic ``contoso`` ids only."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    OPERATIONS,
    policy,
    role,
)
from neurosphere_api.metrics.product import ProductMetricsPlane, configure_product_metrics
from neurosphere_core.auth.scope import Role, customer_control_domain_id
from neurosphere_core.auth.scope.policy_admin import InMemoryPolicyAdminRepository
from neurosphere_core.product_metrics import (
    InMemoryUsageStore,
    full_weeks_before,
    week_digest,
)
from ui_adapters_api.adapter_support import (  # pyright: ignore[reportMissingImports]
    World,
    make_world,
)

BASE = "/api/v1/metrics/product"
CONTROL = customer_control_domain_id("commercial", "contoso")
VIEWER = "00000000-0000-4000-8000-0000000000d1"
ANALYST = "00000000-0000-4000-8000-0000000000d2"
AUDITOR = "00000000-0000-4000-8000-0000000000d3"
OUTSIDER = "00000000-0000-4000-8000-0000000000d4"
NOBODY = "00000000-0000-4000-8000-0000000000d5"
EXPIRED = "00000000-0000-4000-8000-0000000000d6"
DOMAIN_ADMIN = "00000000-0000-4000-8000-0000000000d7"
CUSTOMER_ADMIN = "00000000-0000-4000-8000-0000000000d8"
NOW = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)  # ISO week 2026-W52
TTL = 120 * 86_400


class StubMatcher:
    def __init__(self, accepts: int = 3, rejects: int = 1) -> None:
        self.accepts, self.rejects = accepts, rejects
        self.calls: list[tuple[str, datetime, datetime]] = []

    async def metrics(self, scope: Any, domain: str, since: datetime, until: datetime) -> Any:
        self.calls.append((domain, since, until))
        return SimpleNamespace(
            matches=9,
            matches_with_feedback=4,
            accepts=self.accepts,
            rejects=self.rejects,
            acceptance_rate=None,
        )


@dataclass
class MetricsWorld:
    world: World
    usage: InMemoryUsageStore
    matcher: StubMatcher

    @property
    def app(self) -> Any:
        return self.world.h.app

    def get(self, who: str | None, path: str, **params: Any) -> Any:
        return self.world.h.client.get(
            path, headers=self.world.headers(who) if who else {}, params=params or None
        )

    def fill_usage(self, per_week: list[int], turns_per_week: int = 6) -> list[str]:
        weeks = full_weeks_before(NOW, len(per_week))

        async def run() -> None:
            for week, users in zip(weeks, per_week, strict=True):
                for i in range(users):
                    digest = week_digest("contoso", week, f"principal-{week}-{i}")
                    await self.usage.record_active_user("contoso", week, digest, ttl_seconds=TTL)
                for i in range(turns_per_week):
                    outcome = "done" if i % 3 else "abstain"
                    await self.usage.record_turn(
                        "contoso",
                        week,
                        f"{week}-t{i}",
                        outcome,
                        100 + i,
                        ttl_seconds=TTL,  # type: ignore[arg-type]
                    )

        asyncio.run(run())
        return weeks

    def operations(self, chain: str = "contoso.finance") -> list[str]:
        return [str(r.operation) for r in self.world.records(chain)]


def build(*, origin: str = "synthetic") -> MetricsWorld:
    world = make_world()
    h = world.h
    for p in (
        policy(VIEWER, role(Role.VIEWER, FINANCE)),
        policy(ANALYST, role(Role.ANALYST, FINANCE)),
        policy(AUDITOR, role(Role.SECURITY_AUDITOR, FINANCE)),
        policy(OUTSIDER, role(Role.ANALYST, OPERATIONS)),
        policy(NOBODY),
        policy(EXPIRED, role(Role.ANALYST, FINANCE, expires_in=1)),
        policy(DOMAIN_ADMIN, role(Role.ADMIN, FINANCE)),
        policy(
            CUSTOMER_ADMIN,
            role(Role.ADMIN, FINANCE, CONTROL),
            memberships=(FINANCE, CONTROL),
        ),
    ):
        h.repo.put_principal(p)
    usage = InMemoryUsageStore()
    matcher = StubMatcher()
    configure_product_metrics(
        h.app,
        ProductMetricsPlane(
            usage=usage,
            reason=None,
            data_origin=origin,  # type: ignore[arg-type]
            clock=lambda: NOW,
        ),
    )
    h.app.state.agent_matcher = matcher
    h.app.state.catalog_repository = world.repo
    h.app.state.identity_admin = SimpleNamespace(policy_admin=InMemoryPolicyAdminRepository(h.repo))
    return MetricsWorld(world, usage, matcher)
