"""Workload decision API builder (PRP-114): installs ``app.state.governance_decide``.

Component ``governance_decide`` is OPTIONAL and runs after ``governance`` (it reuses the PRP-105
plane's stores). Rules, in order:

1. ``NS_GOVERNANCE_DECIDE_*`` invalid -> ``failed`` ``governance_decide_settings_invalid``.
2. ``NS_GOVERNANCE_DECIDE_ENABLED=false`` -> ``disabled``: ``POST /api/v1/governance/decide``
   answers 503 ``capability_unavailable`` after authenticating, and every SDK guard falls back to
   its failure mode (fail-open by default). This is the rollback switch of the runbook.
3. No governance policy plane: ``disabled`` when governance is off by setting; ``failed``
   (``governance_policy_unavailable``) when governance broke (invalid settings or seed);
   ``disabled`` when it merely has no backend.
4. No catalog repository, or no ``admin_config`` store for the domain registry: ``disabled`` with
   the reason code logged.
5. Otherwise a :class:`~neurosphere_api.governance.decide.DecideService` over its OWN
   :class:`PolicyDecider` (the plane's stores and catalog, no audit recorder: the service writes
   ``govpolicy.decide`` itself with the producer and request ref), the ``enforcement`` stored
   setting from the start-up snapshot, a per-producer decision rate limiter, and the PRP-107
   publisher when the notifications component is up. Component ``ok``.

Setting: ``NS_GOVERNANCE_DECIDE_ENABLED`` (default true).
"""

from __future__ import annotations

import logging
from typing import Final

from neurosphere_core.admin import AdminConfigRepository, InMemoryAdminConfigRepository
from neurosphere_core.auth.scope import InMemoryPolicyRepository
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.governance.policy import PolicyDecider
from neurosphere_core.platform.registry import PortName
from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_api.admin.system.stored import STORED_SETTINGS
from neurosphere_api.governance.decide.alerts import FailOpenAlerts
from neurosphere_api.governance.decide.limits import DecideRateLimiter, EnforcementSettings
from neurosphere_api.governance.decide.locate import CatalogAgentLocator, RegisteredDomains
from neurosphere_api.governance.decide.models import DecideCounters
from neurosphere_api.governance.decide.router import configure_decide
from neurosphere_api.governance.decide.service import DecideService
from neurosphere_api.governance.policy.deps import OFF_REASON_ATTRIBUTE as GOVPOLICY_OFF_REASON
from neurosphere_api.governance.policy.deps import STATE_ATTRIBUTE as GOVPOLICY_STATE
from neurosphere_api.governance.policy.deps import GovernancePolicyPlane
from neurosphere_api.runtime.builders import (
    CATALOG_REPOSITORY,
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
)
from neurosphere_api.runtime.builders.governance import SEED_INVALID as GOVPOLICY_SEED_INVALID
from neurosphere_api.runtime.builders.governance import (
    SETTINGS_INVALID as GOVPOLICY_SETTINGS_INVALID,
)
from neurosphere_api.runtime.builders.notifications import NOTIFICATIONS

__all__ = ["BUILDER", "COMPONENTS", "GovernanceDecideSettings", "build"]

COMPONENTS: Final = ("governance_decide",)
_COMPONENT: Final = "governance_decide"
SETTINGS_INVALID: Final = "governance_decide_settings_invalid"
GOVERNANCE_UNAVAILABLE: Final = "governance_policy_unavailable"
_GOVERNANCE_BROKEN: Final = frozenset({GOVPOLICY_SETTINGS_INVALID, GOVPOLICY_SEED_INVALID})

_log = logging.getLogger("neurosphere_api.runtime")


class GovernanceDecideSettings(BaseSettings):
    """``NS_GOVERNANCE_DECIDE_*``."""

    model_config = SettingsConfigDict(
        env_prefix="NS_GOVERNANCE_DECIDE_", frozen=True, extra="ignore", hide_input_in_errors=True
    )

    enabled: bool = True


def _admin_repository(ctx: BuildContext) -> AdminConfigRepository:
    """The ``admin_config`` store the domain registry reads (the admin builders' choice)."""
    cloud = ctx.settings.cloud_profile.cloud.value
    override = ctx.overrides.backend("admin_config_repository")
    if override is not None:
        if not isinstance(override, AdminConfigRepository):
            raise ComponentUnavailableError("admin_config_override_invalid")
        return override
    if isinstance(ctx.overrides.policy_repository, InMemoryPolicyRepository):
        return InMemoryAdminConfigRepository(cloud=cloud)  # type: ignore[arg-type]
    return ctx.port(PortName.admin_config_store, cloud=cloud)


def _no_plane(ctx: BuildContext) -> None:
    off_reason = getattr(ctx.app.state, GOVPOLICY_OFF_REASON, None)
    if off_reason == "setting_off":
        _log.info("component %s disabled: governance policy is off", _COMPONENT)
        ctx.disabled(_COMPONENT)
        return
    _log.warning(
        "component %s unavailable: %s (governance policy off reason: %s); SDK guards fall back "
        "to their failure mode",
        _COMPONENT,
        GOVERNANCE_UNAVAILABLE,
        off_reason,
    )
    if off_reason in _GOVERNANCE_BROKEN:
        ctx.failed(_COMPONENT, GOVERNANCE_UNAVAILABLE)
    else:
        ctx.disabled(_COMPONENT)


def build(ctx: BuildContext) -> None:
    configure_decide(ctx.app, None)
    try:
        settings = GovernanceDecideSettings()
    except ValidationError:
        ctx.failed(_COMPONENT, SETTINGS_INVALID)
        return
    if not settings.enabled:
        _log.warning(
            "component %s disabled by NS_GOVERNANCE_DECIDE_ENABLED=false: SDK guards answer "
            "with their failure mode",
            _COMPONENT,
        )
        ctx.disabled(_COMPONENT)
        return
    plane = getattr(ctx.app.state, GOVPOLICY_STATE, None)
    if not isinstance(plane, GovernancePolicyPlane):
        _no_plane(ctx)
        return
    shared = ctx.maybe_shared(CATALOG_REPOSITORY)
    if not isinstance(shared, CatalogRepository):
        _log.warning("component %s disabled: catalog_repository_unavailable", _COMPONENT)
        ctx.disabled(_COMPONENT)
        return
    try:
        repository = _admin_repository(ctx)
    except ComponentUnavailableError as exc:
        _log.warning("component %s disabled: %s", _COMPONENT, exc.reason)
        ctx.disabled(_COMPONENT)
        return
    enforcement = EnforcementSettings(ctx.maybe_shared(STORED_SETTINGS))
    decider = PolicyDecider(
        plane.policies, plane.bindings, plane.exceptions, catalog=shared, settings=enforcement
    )
    notifications = ctx.maybe_shared(NOTIFICATIONS)
    counters = DecideCounters()
    service = DecideService(
        decider=decider,
        catalog=shared,
        locator=CatalogAgentLocator(shared, RegisteredDomains(repository)),
        settings=enforcement,
        limiter=DecideRateLimiter(enforcement.rate_per_minute),
        audit=plane.audit,
        alerts=FailOpenAlerts(
            counters,
            plane.audit,
            notifications.publisher if notifications is not None else None,
        ),
        counters=counters,
        clock=plane.clock,
    )
    configure_decide(ctx.app, service)
    ctx.ok(_COMPONENT)


BUILDER: Final = BuilderSpec("governance_decide", COMPONENTS, build)
