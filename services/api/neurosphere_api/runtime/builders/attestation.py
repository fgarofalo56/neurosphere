"""Attestation campaigns builder (PRP-130 item 5): installs ``app.state.attestation``.

Component ``attestation`` is OPTIONAL and never blocks readiness unless misconfigured:

1. ``NS_ATTESTATION_*`` (API side) invalid -> ``failed`` ``attestation_settings_invalid``.
2. ``NS_ATTESTATION_ENABLED=false`` -> ``disabled`` (``setting_off``). The campaign and obligation
   lists answer 200 ``available: false``; every other attestation route answers 503
   ``attestation_unconfigured``.
3. ``NS_ATTESTATION_BACKEND=memory`` outside ``NS_ENV=local`` -> ``failed``
   ``attestation_memory_not_local``.
4. No audit repository or no catalog repository from the data builder -> ``disabled`` with the
   reason code (``audit_unavailable`` / ``catalog_unavailable``).
5. Stores: ``ctx.overrides.backend("attestation_stores")`` (tests), else ``memory`` (local only),
   else Cosmos on the shared database (containers ``attestations`` and ``attestation_campaigns``
   from the stores registry; builders never create containers). Cosmos absent under
   ``NS_ENV=local`` falls back to memory; elsewhere the component is ``disabled``.

The subject directory reads the catalog WITH THE CALLER'S SCOPE; the maker of an agent comes from
the catalog revision store when that optional component is on (without it the maker rule cannot
apply, which the runbook states). The worker role is separate (``NS_WORKER_ROLES=attestation``).

Settings: ``NS_ATTESTATION_ENABLED`` (default true), ``NS_ATTESTATION_BACKEND`` (``cosmos``
default, ``memory`` under ``NS_ENV=local`` only). The worker reads its interval and budgets from
the same prefix.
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
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
)

__all__ = ["BUILDER", "COMPONENTS", "AttestationApiSettings", "build"]

COMPONENTS: Final = ("attestation",)
_COMPONENT: Final = "attestation"
_log = logging.getLogger("neurosphere_api.runtime")


class AttestationApiSettings(BaseSettings):
    """``NS_ATTESTATION_*`` as the API reads them (see the module docstring)."""

    model_config = SettingsConfigDict(
        env_prefix="NS_ATTESTATION_", frozen=True, extra="ignore", hide_input_in_errors=True
    )

    enabled: bool = True
    backend: Literal["cosmos", "memory"] = "cosmos"


def _stores(ctx: BuildContext, settings: AttestationApiSettings) -> object:
    from neurosphere_core.catalog.attestation import (
        AttestationStores,
        in_memory_attestation_stores,
    )

    override = ctx.overrides.backend("attestation_stores")
    if override is not None:
        if not isinstance(override, AttestationStores):
            raise ComponentUnavailableError("attestation_stores_override_invalid")
        return override
    if settings.backend == "memory":
        return in_memory_attestation_stores()
    try:
        database = ctx.port(ApiPortName.cosmos_database)
    except ComponentUnavailableError as exc:
        if ctx.settings.env != "local" or exc.reason == "platform_backend_missing":
            raise
        return in_memory_attestation_stores()
    from neurosphere_core.catalog.attestation.cosmos_store import attestation_stores_on_database

    return attestation_stores_on_database(database)


def _off(ctx: BuildContext, reason: str) -> None:
    from neurosphere_api.catalog.attestation import configure_attestation

    configure_attestation(ctx.app, None, reason)
    _log.warning("component %s disabled: %s", _COMPONENT, reason)
    ctx.disabled(_COMPONENT)


def build(ctx: BuildContext) -> None:
    # Local imports keep the attestation package out of import time for every other builder.
    from neurosphere_core.audit import AuditRepository
    from neurosphere_core.catalog.attestation import AttestationStores
    from neurosphere_core.catalog.attestation.directory import CatalogSubjectDirectory
    from neurosphere_core.catalog.attestation.service import AttestationService

    from neurosphere_api.catalog.attestation import configure_attestation

    configure_attestation(ctx.app, None, "attestation_unconfigured")
    try:
        settings = AttestationApiSettings()
    except ValidationError:
        configure_attestation(ctx.app, None, "attestation_settings_invalid")
        ctx.failed(_COMPONENT, "attestation_settings_invalid")
        return
    if not settings.enabled:
        _off(ctx, "setting_off")
        return
    if settings.backend == "memory" and ctx.settings.env != "local":
        configure_attestation(ctx.app, None, "attestation_memory_not_local")
        ctx.failed(_COMPONENT, "attestation_memory_not_local")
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
    if not isinstance(stores, AttestationStores):  # pragma: no cover - _stores returns stores
        _off(ctx, "attestation_stores_invalid")
        return
    revisions = getattr(ctx.app.state, "catalog_revisions", None)
    service = AttestationService(
        stores,
        audit,
        CatalogSubjectDirectory(catalog, revisions),  # type: ignore[arg-type]
    )
    configure_attestation(ctx.app, service, None)
    ctx.ok(_COMPONENT)


BUILDER: Final = BuilderSpec("attestation", COMPONENTS, build)
