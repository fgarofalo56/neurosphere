"""Product metrics builder (PRP-134 item 5): ``app.state.product_metrics`` and
``app.state.copilot_usage_sink``.

Component ``product_metrics`` is OPTIONAL and never blocks readiness unless misconfigured:

1. ``NS_METRICS_*`` invalid -> ``failed`` ``product_metrics_settings_invalid``.
2. ``NS_METRICS_USAGE_ENABLED=false`` -> ``disabled`` (``usage_disabled``): no sink is installed,
   so the copilot records nothing, and the usage blocks report ``unavailable`` with that reason.
   The acceptance and completeness blocks do not depend on the usage store and keep working.
3. ``NS_METRICS_BACKEND=memory`` outside ``NS_ENV=local`` -> ``failed``
   ``product_metrics_memory_not_local``.
4. Store: ``ctx.overrides.backend("usage_store")`` (tests), else ``memory`` (local only), else
   Cosmos on the shared database (container ``product_usage`` from the stores registry; builders
   never create containers). Cosmos absent under ``NS_ENV=local`` falls back to memory; elsewhere
   the component is ``disabled`` with the port's reason code and the rest of the app boots.

The sink installed on ``app.state.copilot_usage_sink`` is the only thing the copilot router knows
about; it schedules its writes and never waits on the store. Settings: ``NS_METRICS_BACKEND``
(``cosmos`` default, ``memory`` under ``NS_ENV=local`` only), ``NS_METRICS_DATA_ORIGIN``
(``auto`` default: ``synthetic`` under ``NS_ENV=local``, else ``real``; a demo deployment sets
``synthetic``), plus the core settings ``NS_METRICS_USAGE_ENABLED``, ``NS_METRICS_USAGE_TTL_DAYS``,
``NS_METRICS_MIN_GROUP`` and the optional ``NS_METRICS_DIGEST_SALT``.
"""

from __future__ import annotations

import logging
from typing import Final, Literal

from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import (
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
)

__all__ = ["BUILDER", "COMPONENTS", "ProductMetricsSettings", "build"]

COMPONENTS: Final = ("product_metrics",)
_NAME: Final = "product_metrics"
_log = logging.getLogger("neurosphere_api.runtime")


class ProductMetricsSettings(BaseSettings):
    """``NS_METRICS_BACKEND`` and ``NS_METRICS_DATA_ORIGIN`` (see the module docstring)."""

    model_config = SettingsConfigDict(
        env_prefix="NS_METRICS_", frozen=True, extra="ignore", hide_input_in_errors=True
    )

    backend: Literal["cosmos", "memory"] = "cosmos"
    data_origin: Literal["auto", "synthetic", "real"] = "auto"


def _store(ctx: BuildContext, settings: ProductMetricsSettings) -> object:
    from neurosphere_core.product_metrics import InMemoryUsageStore

    override = ctx.overrides.backend("usage_store")
    if override is not None:
        return override
    if settings.backend == "memory":
        return InMemoryUsageStore()
    try:
        database = ctx.port(ApiPortName.cosmos_database)
    except ComponentUnavailableError as exc:
        if ctx.settings.env != "local" or exc.reason == "platform_backend_missing":
            raise
        return InMemoryUsageStore()
    from neurosphere_core.product_metrics.cosmos_store import usage_store_on_database

    return usage_store_on_database(database)


def _install(ctx: BuildContext, usage: object | None, reason: str | None, origin: str) -> None:
    from neurosphere_core.product_metrics import UsageStore

    from neurosphere_api.metrics.product import ProductMetricsPlane, configure_product_metrics

    store = usage if isinstance(usage, UsageStore) else None
    configure_product_metrics(
        ctx.app,
        ProductMetricsPlane(
            usage=store,
            reason=reason if store is None else None,
            data_origin="synthetic" if origin == "synthetic" else "real",
        ),
    )


def build(ctx: BuildContext) -> None:
    from neurosphere_core.product_metrics import (
        StoreUsageSink,
        UsageStore,
        digest_salt,
        ttl_days,
        usage_enabled,
    )

    ctx.app.state.copilot_usage_sink = None
    try:
        settings = ProductMetricsSettings()
    except ValidationError:
        _install(ctx, None, "product_metrics_settings_invalid", "real")
        ctx.failed(_NAME, "product_metrics_settings_invalid")
        return
    origin = settings.data_origin
    if origin == "auto":
        origin = "synthetic" if ctx.settings.env == "local" else "real"
    if settings.backend == "memory" and ctx.settings.env != "local":
        _install(ctx, None, "product_metrics_memory_not_local", origin)
        ctx.failed(_NAME, "product_metrics_memory_not_local")
        return
    if not usage_enabled():
        _install(ctx, None, "usage_disabled", origin)
        ctx.disabled(_NAME)
        _log.warning("component %s disabled: usage_disabled", _NAME)
        return
    try:
        store = _store(ctx, settings)
    except ComponentUnavailableError as exc:
        _install(ctx, None, exc.reason, origin)
        ctx.disabled(_NAME)
        _log.warning("component %s disabled: %s", _NAME, exc.reason)
        return
    if not isinstance(store, UsageStore):
        _install(ctx, None, "usage_store_invalid", origin)
        ctx.failed(_NAME, "usage_store_invalid")
        return
    ctx.app.state.copilot_usage_sink = StoreUsageSink(
        store, ttl_days=ttl_days(), salt=digest_salt()
    )
    _install(ctx, store, None, origin)
    ctx.ok(_NAME)


BUILDER: Final = BuilderSpec("product_metrics", COMPONENTS, build)
