"""Settings and builder of the shadow-AI identity rule in the ``detections`` role (PRP-126).

``NS_WORKER_DETECT_SHADOW_AI_*``; the rule runs inside PRP-61's role, under its domain
(``NS_WORKER_DETECT_DOMAIN_ID``) and interval. Off by default: it needs the ``entra_shadow_ai``
connector's usage reports. No secret settings.

* ``ENABLED``: run the rule.
* ``APPROVED_APPS``: comma-separated application ids the customer has sanctioned (at most 200).
* ``WINDOW_DAYS``: days of usage reports the rule reads (1 to 90, default 30).
* ``ALIAS_SOURCES``: catalog alias source ids that may carry an application id (default
  ``entra``).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_core.detections.shadow_ai.reader import UsageLister, UsageReportObservationReader
from neurosphere_core.detections.shadow_ai.rule import ShadowAiIdentityRule
from neurosphere_core.detections.shadow_ai.sanctioned import (
    AliasResolver,
    RepositoryAliasLookup,
    SanctionedResolver,
    parse_approved,
)

__all__ = ["ShadowAiSettings", "build_shadow_ai_rule"]


class ShadowAiSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NS_WORKER_DETECT_SHADOW_AI_", frozen=True, extra="ignore"
    )

    enabled: bool = False
    approved_apps: str | None = None
    window_days: int = Field(default=30, ge=1, le=90)
    alias_sources: str = "entra"

    def approved_app_ids(self) -> frozenset[str]:
        """``ValueError`` on a malformed list (the role turns it into a config error)."""
        return parse_approved(self.approved_apps)

    def alias_source_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(s.strip() for s in self.alias_sources.split(",") if s.strip()))


def build_shadow_ai_rule(
    settings: ShadowAiSettings,
    *,
    cloud: str,
    customer_id: str,
    domain_id: str,
    usage: UsageLister,
    catalog: AliasResolver | None,
    scope_provider: Callable[[], Awaitable[Any]],
) -> ShadowAiIdentityRule:
    lookup = (
        RepositoryAliasLookup(catalog, scope_provider, alias_sources=settings.alias_source_ids())
        if catalog is not None
        else None
    )
    return ShadowAiIdentityRule(
        cloud=cloud,
        customer_id=customer_id,
        reader=UsageReportObservationReader(
            usage, customer_id=customer_id, cloud=cloud, window_days=settings.window_days
        ),
        resolver=SanctionedResolver(settings.approved_app_ids(), lookup),
        domain_id=domain_id,
        window_days=settings.window_days,
    )
