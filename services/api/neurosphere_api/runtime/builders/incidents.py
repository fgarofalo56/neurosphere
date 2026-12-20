"""Incidents builder (PRP-132 item 4): installs ``app.state.incidents``.

Component ``incidents`` is OPTIONAL and never blocks readiness unless misconfigured:

1. ``NS_INCIDENTS_*`` invalid -> ``failed`` ``incidents_settings_invalid``.
2. ``NS_INCIDENTS_ENABLED=false`` -> ``disabled`` (``setting_off``). The incident list answers
   200 ``available: false``; every other incident and alert-rule route answers 503
   ``incidents_unconfigured``.
3. ``NS_INCIDENTS_BACKEND=memory`` outside ``NS_ENV=local`` -> ``failed``
   ``incidents_memory_not_local``.
4. No audit repository from the data builder -> ``disabled`` ``audit_unavailable``.
5. Stores: ``ctx.overrides.backend("incident_stores")`` (tests), else ``memory`` (local only),
   else Cosmos on the shared database (containers ``alert_rules`` and ``incidents``, declared by
   PRP-127; builders never create containers). Cosmos absent under ``NS_ENV=local`` falls back
   to memory; elsewhere the component is ``disabled`` with the port's reason code.

Collaborators (each optional): the PRP-107 notification publisher (status changes publish
``incident_status_changed``; without it nothing is published) and a policy-store permission
recheck over the shared policy and revocation stores, used to check that an assignee holds
``data.read`` on the incident's domain (without it assignment answers 503
``incident_assignee_check_unavailable``).

Settings: ``NS_INCIDENTS_ENABLED`` (default true), ``NS_INCIDENTS_BACKEND`` (``cosmos``
default, ``memory`` under ``NS_ENV=local`` only).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Final, Literal

from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import (
    AUDIT_REPOSITORY,
    POLICY_REPOSITORY,
    REVOCATION_CHECKER,
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
)

__all__ = ["BUILDER", "COMPONENTS", "IncidentsSettings", "build"]

COMPONENTS: Final = ("incidents",)
_COMPONENT: Final = "incidents"
_log = logging.getLogger("neurosphere_api.runtime")


class IncidentsSettings(BaseSettings):
    """``NS_INCIDENTS_*`` (see the module docstring)."""

    model_config = SettingsConfigDict(
        env_prefix="NS_INCIDENTS_", frozen=True, extra="ignore", hide_input_in_errors=True
    )

    enabled: bool = True
    backend: Literal["cosmos", "memory"] = "cosmos"


def _stores(ctx: BuildContext, settings: IncidentsSettings) -> object:
    from neurosphere_core.incidents import IncidentStores, in_memory_incident_stores

    override = ctx.overrides.backend("incident_stores")
    if override is not None:
        if not isinstance(override, IncidentStores):
            raise ComponentUnavailableError("incident_stores_override_invalid")
        return override
    if settings.backend == "memory":
        return in_memory_incident_stores()
    try:
        database = ctx.port(ApiPortName.cosmos_database)
    except ComponentUnavailableError as exc:
        if ctx.settings.env != "local" or exc.reason == "platform_backend_missing":
            raise
        return in_memory_incident_stores()
    from neurosphere_core.incidents.cosmos_store import incident_stores_on_database

    return incident_stores_on_database(database)


def _off(ctx: BuildContext, reason: str) -> None:
    from neurosphere_api.incidents import configure_incidents

    configure_incidents(ctx.app, None, reason)
    _log.warning("component %s disabled: %s", _COMPONENT, reason)
    ctx.disabled(_COMPONENT)


def _assignees(ctx: BuildContext) -> object | None:
    from neurosphere_core.actions.recheck import PolicyPermissionRechecker

    override = ctx.overrides.backend("incident_assignees")
    if override is not None:
        return override
    policies = ctx.maybe_shared(POLICY_REPOSITORY)
    revocation = ctx.maybe_shared(REVOCATION_CHECKER)
    if policies is None or revocation is None:
        return None
    clock: Callable[[], float] = ctx.overrides.clock or time.time

    def now() -> datetime:
        return datetime.fromtimestamp(clock(), UTC)

    return PolicyPermissionRechecker(
        cloud=ctx.settings.cloud_profile.cloud,
        policy_repository=policies,
        revocation_checker=revocation,
        clock=now,
    )


def build(ctx: BuildContext) -> None:
    # Local imports keep the incident package out of import time for every other builder.
    from neurosphere_core.actions.permissions import PermissionRechecker
    from neurosphere_core.audit import AuditRepository
    from neurosphere_core.incidents import IncidentStores
    from neurosphere_core.incidents.service import IncidentService

    from neurosphere_api.incidents import configure_incidents
    from neurosphere_api.runtime.builders.notifications import NOTIFICATIONS

    configure_incidents(ctx.app, None, "incidents_unconfigured")
    try:
        settings = IncidentsSettings()
    except ValidationError:
        configure_incidents(ctx.app, None, "incidents_settings_invalid")
        ctx.failed(_COMPONENT, "incidents_settings_invalid")
        return
    if not settings.enabled:
        _off(ctx, "setting_off")
        return
    if settings.backend == "memory" and ctx.settings.env != "local":
        configure_incidents(ctx.app, None, "incidents_memory_not_local")
        ctx.failed(_COMPONENT, "incidents_memory_not_local")
        return
    audit = ctx.maybe_shared(AUDIT_REPOSITORY)
    if not isinstance(audit, AuditRepository):
        _off(ctx, "audit_unavailable")
        return
    try:
        stores = _stores(ctx, settings)
    except ComponentUnavailableError as exc:
        _off(ctx, exc.reason)
        return
    if not isinstance(stores, IncidentStores):  # pragma: no cover - _stores returns stores
        _off(ctx, "incident_stores_invalid")
        return
    assignees = _assignees(ctx)
    plane = ctx.maybe_shared(NOTIFICATIONS)
    service = IncidentService(
        stores,
        audit,
        assignees=assignees if isinstance(assignees, PermissionRechecker) else None,
        publisher=plane.publisher if plane is not None else None,
    )
    configure_incidents(ctx.app, service, None)
    ctx.ok(_COMPONENT)


BUILDER: Final = BuilderSpec("incidents", COMPONENTS, build)
