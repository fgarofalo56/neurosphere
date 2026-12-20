"""CI/CD registration check builder (PRP-129): installs ``app.state.governance_checks``.

Component ``governance_checks`` is OPTIONAL and runs after ``risk``, ``catalog_revisions`` and
``governance`` (it reads their planes). Rules, in order:

1. ``NS_GOV_CHECK_*`` or ``NS_RISK_ASSESSMENT_REQUIRED_TIERS`` invalid -> ``failed``
   ``governance_checks_settings_invalid`` (the route answers 404).
2. ``NS_GOV_CHECK_ENABLED=false`` -> ``disabled``: the route answers 404 as if absent, so a
   pipeline's Action exits 2 (could not decide). This is the rollback switch.
3. No catalog repository -> ``disabled`` (``catalog_unavailable``).
4. Otherwise a :class:`~neurosphere_core.governance.checks.RegistrationChecker` over the catalog
   repository and three adapters that read ``app.state`` at call time: the PRP-105 policy plane
   (approvals through PRP-108's ``RegistrationCheck``, open violations), the PRP-127 risk
   register, and no safety reader until PRP-131 ships. A plane that is off makes its check
   ``unknown`` with ``policy_plane_unavailable`` / ``risk_register_unavailable``, never
   ``pass``. The per-principal rate limiter is in memory per replica. Component ``ok``.

Settings: ``NS_GOV_CHECK_ENABLED`` (default true), ``NS_GOV_CHECK_FAIL_ON`` (default
``registered,approved,policy_clean``), ``NS_GOV_CHECK_MIN_SEVERITY`` (default ``high``),
``NS_GOV_CHECK_RATE_PER_MINUTE`` (60), ``NS_GOV_CHECK_BURST`` (20) and
``NS_RISK_ASSESSMENT_REQUIRED_TIERS`` (comma-separated tier tokens, default empty: the customer
decides which recorded tiers need an approved assessment, GD-36).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated, Final, Literal

from pydantic import AliasChoices, Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from neurosphere_api.runtime.builders import CATALOG_REPOSITORY, BuildContext, BuilderSpec

__all__ = ["BUILDER", "COMPONENTS", "GovCheckSettings", "build"]

COMPONENTS: Final = ("governance_checks",)
_COMPONENT: Final = "governance_checks"
SETTINGS_INVALID: Final = "governance_checks_settings_invalid"
_CHECKS: Final = frozenset(
    {"registered", "approved", "policy_clean", "risk_assessed", "safety_evaluated"}
)
_TIERS: Final = frozenset({"prohibited", "high", "limited", "minimal", "not_determined"})

_log = logging.getLogger("neurosphere_api.runtime")


def _split(value: object) -> object:
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return value


class GovCheckSettings(BaseSettings):
    """``NS_GOV_CHECK_*`` plus ``NS_RISK_ASSESSMENT_REQUIRED_TIERS``."""

    model_config = SettingsConfigDict(
        env_prefix="NS_GOV_CHECK_", frozen=True, extra="ignore", hide_input_in_errors=True
    )

    enabled: bool = True
    fail_on: Annotated[list[str], NoDecode] = ["registered", "approved", "policy_clean"]
    min_severity: Literal["low", "medium", "high", "critical"] = "high"
    rate_per_minute: int = Field(default=60, ge=1, le=6000)
    burst: int = Field(default=20, ge=1, le=1000)
    required_assessment_tiers: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        validation_alias=AliasChoices(
            "NS_RISK_ASSESSMENT_REQUIRED_TIERS", "required_assessment_tiers"
        ),
    )

    @field_validator("fail_on", mode="before")
    @classmethod
    def _fail_on(cls, value: object) -> object:
        items = _split(value)
        if isinstance(items, list) and any(i not in _CHECKS for i in items):
            raise ValueError("unknown check name")
        return items

    @field_validator("required_assessment_tiers", mode="before")
    @classmethod
    def _tiers(cls, value: object) -> object:
        items = _split(value)
        if isinstance(items, list) and any(i not in _TIERS for i in items):
            raise ValueError("unknown tier token")
        return items


def _now() -> datetime:
    return datetime.now(UTC)


def build(ctx: BuildContext) -> None:
    # Local imports keep the check engine out of import time for every other builder.
    from neurosphere_core.catalog import CatalogRepository
    from neurosphere_core.governance.checks import CheckSettings, RegistrationChecker

    from neurosphere_api.governance.checks import (
        GovCheckPlane,
        GovCheckRateLimiter,
        configure_governance_checks,
    )
    from neurosphere_api.governance.checks.readers import (
        CatalogRepositoryReader,
        PolicyApprovalReader,
        PolicyViolationReader,
        RiskRegisterAdapter,
    )

    configure_governance_checks(ctx.app, None)
    try:
        settings = GovCheckSettings()
    except ValidationError:
        ctx.failed(_COMPONENT, SETTINGS_INVALID)
        return
    if not settings.enabled:
        _log.warning(
            "component %s disabled by NS_GOV_CHECK_ENABLED=false: the registration check route "
            "answers 404",
            _COMPONENT,
        )
        ctx.disabled(_COMPONENT)
        return
    catalog = ctx.maybe_shared(CATALOG_REPOSITORY)
    if not isinstance(catalog, CatalogRepository):
        _log.warning("component %s disabled: catalog_unavailable", _COMPONENT)
        ctx.disabled(_COMPONENT)
        return
    checker = RegistrationChecker(
        CatalogRepositoryReader(catalog),
        settings=CheckSettings(
            fail_on=frozenset(settings.fail_on),  # type: ignore[arg-type]
            min_severity=settings.min_severity,
            required_assessment_tiers=frozenset(settings.required_assessment_tiers),
        ),
        approvals=PolicyApprovalReader(ctx.app),
        violations=PolicyViolationReader(ctx.app),
        risk=RiskRegisterAdapter(ctx.app),
        safety=None,  # PRP-131 (W32) supplies a SafetyReader; until then: unknown
    )
    configure_governance_checks(
        ctx.app,
        GovCheckPlane(
            checker=checker,
            limiter=GovCheckRateLimiter(settings.rate_per_minute, settings.burst),
            clock=_now,
        ),
    )
    ctx.ok(_COMPONENT)


BUILDER: Final = BuilderSpec("governance_checks", COMPONENTS, build)
