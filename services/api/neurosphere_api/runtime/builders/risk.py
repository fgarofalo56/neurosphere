"""AI system register builder (PRP-127 item 5): installs ``app.state.risk_register``.

Component ``risk_register`` is OPTIONAL and never blocks readiness unless misconfigured:

1. ``NS_RISK_REGISTER_*`` invalid -> ``failed`` ``risk_settings_invalid``.
2. ``NS_RISK_REGISTER_ENABLED=false`` -> ``disabled`` (``setting_off``). Nothing else is read;
   the systems list answers 200 ``available: false`` and the other routes 503
   ``risk_register_unconfigured``.
3. ``NS_RISK_REGISTER_BACKEND=memory`` outside ``NS_ENV=local`` -> ``failed``
   ``risk_memory_not_local`` (a deployment never keeps the register in process memory).
4. No audit repository or no catalog repository from the data builder -> ``disabled`` with the
   reason code logged (``audit_unavailable`` / ``catalog_unavailable``). Without a HITL service
   the register works and submitting an assessment answers 409 ``hitl_unconfigured``.
5. Stores: ``ctx.overrides.backend("risk_stores")`` (tests), else ``memory`` (local only), else
   Cosmos on the shared database (``ApiPortName.cosmos_database``; containers ``ai_systems``,
   ``risk_determinations``, ``impact_assessments`` from the stores registry; builders never
   create containers). Cosmos absent under ``NS_ENV=local`` falls back to memory; elsewhere the
   component is ``disabled`` with the port's reason code.

Members are checked through the catalog repository WITH THE CALLER'S SCOPE
(``catalog_member_lookup``); the control library is read only, on first use.

Settings: ``NS_RISK_REGISTER_ENABLED`` (default true), ``NS_RISK_REGISTER_BACKEND`` (``cosmos``
default, ``memory`` under ``NS_ENV=local`` only).
"""

from __future__ import annotations

import logging
from typing import Final, Literal

from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import (
    AUDIT_REPOSITORY,
    CATALOG_REPOSITORY,
    HITL_SERVICE,
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
)

__all__ = ["BUILDER", "COMPONENTS", "RiskRegisterSettings", "build"]

COMPONENTS: Final = ("risk_register",)
_COMPONENT: Final = "risk_register"
_log = logging.getLogger("neurosphere_api.runtime")


class RiskRegisterSettings(BaseSettings):
    """``NS_RISK_REGISTER_*`` (see the module docstring)."""

    model_config = SettingsConfigDict(
        env_prefix="NS_RISK_REGISTER_", frozen=True, extra="ignore", hide_input_in_errors=True
    )

    enabled: bool = True
    backend: Literal["cosmos", "memory"] = "cosmos"


def _stores(ctx: BuildContext, settings: RiskRegisterSettings) -> object:
    from neurosphere_core.risk import RiskStores, in_memory_risk_stores

    override = ctx.overrides.backend("risk_stores")
    if override is not None:
        if not isinstance(override, RiskStores):
            raise ComponentUnavailableError("risk_stores_override_invalid")
        return override
    if settings.backend == "memory":
        return in_memory_risk_stores()
    try:
        database = ctx.port(ApiPortName.cosmos_database)
    except ComponentUnavailableError as exc:
        if ctx.settings.env != "local" or exc.reason == "platform_backend_missing":
            raise
        return in_memory_risk_stores()
    from neurosphere_core.risk.cosmos_store import risk_stores_on_database

    return risk_stores_on_database(database)


def _off(ctx: BuildContext, reason: str) -> None:
    from neurosphere_api.risk import configure_risk_register

    configure_risk_register(ctx.app, None, reason)
    _log.warning("component %s disabled: %s", _COMPONENT, reason)
    ctx.disabled(_COMPONENT)


def build(ctx: BuildContext) -> None:
    # Local imports keep the register out of import time for every other builder.
    from neurosphere_core.audit import AuditRepository
    from neurosphere_core.risk import RiskRegisterReader, RiskRegisterService, RiskStores

    from neurosphere_api.risk import (
        RiskPlane,
        catalog_member_lookup,
        configure_risk_register,
        library_control_ids,
    )

    configure_risk_register(ctx.app, None, "risk_register_unconfigured")
    try:
        settings = RiskRegisterSettings()
    except ValidationError:
        configure_risk_register(ctx.app, None, "risk_settings_invalid")
        ctx.failed(_COMPONENT, "risk_settings_invalid")
        return
    if not settings.enabled:
        _off(ctx, "setting_off")
        return
    if settings.backend == "memory" and ctx.settings.env != "local":
        configure_risk_register(ctx.app, None, "risk_memory_not_local")
        ctx.failed(_COMPONENT, "risk_memory_not_local")
        return
    audit = ctx.maybe_shared(AUDIT_REPOSITORY)
    if not isinstance(audit, AuditRepository):
        _off(ctx, "audit_unavailable")
        return
    catalog = ctx.maybe_shared(CATALOG_REPOSITORY)
    if catalog is None:
        _off(ctx, "catalog_unavailable")
        return
    try:
        stores = _stores(ctx, settings)
    except ComponentUnavailableError as exc:
        _off(ctx, exc.reason)
        return
    if not isinstance(stores, RiskStores):  # pragma: no cover - _stores returns RiskStores
        _off(ctx, "risk_stores_invalid")
        return
    service = RiskRegisterService(
        stores,
        audit,
        ctx.maybe_shared(HITL_SERVICE),
        catalog_member_lookup(catalog),
        library_control_ids,
    )
    configure_risk_register(ctx.app, RiskPlane(service, RiskRegisterReader(stores)), None)
    ctx.ok(_COMPONENT)


BUILDER: Final = BuilderSpec("risk", COMPONENTS, build)
