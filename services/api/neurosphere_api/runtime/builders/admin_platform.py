"""Platform admin builder (PRP-44 item 4): installs ``app.state.admin_platform``.

Component ``admin_platform`` is OPTIONAL: a deployment without it still serves (defaults for the
review policy, no domain registry), and the routes answer 503 ``admin_platform_unconfigured``. It
reports ``disabled`` (reason code logged) when the Cosmos client is not available. The audit
repository is read per request: without it every mutation fails closed.

* Stores: ``backend("admin_config_repository")`` or the ``CosmosAdminConfigRepository`` on the ONE
  shared Cosmos client; ``backend("price_snapshot_store")`` or a SYNC Cosmos client (the price
  snapshot protocol is sync; the admin service always calls it through ``asyncio.to_thread``)
  closed with the composition.
* Publishes ``DOMAIN_REGISTRY`` (the identity routes reject an unregistered domain through it
  once the registry holds a domain).
* Startup hook: applies the stored review policy to the shared ``REVIEW_POLICIES`` registry the
  data builder published, once (no hot reload). A read failure keeps the defaults and logs a
  reason code only.
"""

from __future__ import annotations

import logging
from typing import Final

from neurosphere_core.admin import (
    AdminConfigRepository,
    InMemoryAdminConfigRepository,
)
from neurosphere_core.admin.platform import (
    BudgetAdmin,
    DomainAdmin,
    DomainRegistry,
    PlatformAdmin,
    PriceSheetAdmin,
    ReviewPolicyAdmin,
)
from neurosphere_core.auth.scope import InMemoryPolicyRepository
from neurosphere_core.platform.registry import PortName
from neurosphere_core.platform.target import DeploymentTarget
from neurosphere_core.pricing import InMemoryPriceSnapshotStore, PriceSnapshotStore

from neurosphere_api.admin.platform.service import PlatformAdminPlane, configure_admin_platform
from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import (
    AUDIT_REPOSITORY,
    DOMAIN_REGISTRY,
    REVIEW_POLICIES,
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
)

__all__ = ["BUILDER", "COMPONENTS", "build"]

COMPONENTS: Final = ("admin_platform",)

_log = logging.getLogger("neurosphere_api.runtime")


def _in_memory(ctx: BuildContext) -> bool:
    return isinstance(ctx.overrides.policy_repository, InMemoryPolicyRepository)


def _repository(ctx: BuildContext) -> AdminConfigRepository:
    cloud = ctx.settings.cloud_profile.cloud.value
    override = ctx.overrides.backend("admin_config_repository")
    if override is not None:
        if not isinstance(override, AdminConfigRepository):
            raise ComponentUnavailableError("admin_config_override_invalid")
        return override
    if _in_memory(ctx):
        return InMemoryAdminConfigRepository(cloud=cloud)  # type: ignore[arg-type]
    return ctx.port(PortName.admin_config_store, cloud=cloud)


def _price_store(ctx: BuildContext) -> PriceSnapshotStore:
    override = ctx.overrides.backend("price_snapshot_store")
    if override is not None:
        if not isinstance(override, PriceSnapshotStore):
            raise ComponentUnavailableError("price_snapshot_override_invalid")
        return override
    if _in_memory(ctx):
        return InMemoryPriceSnapshotStore()
    if ctx.settings.platform is not DeploymentTarget.AZURE:
        return ctx.port(PortName.price_snapshot_store)  # the platform's store needs no client
    ctx.port(ApiPortName.cosmos_client)  # same availability gate as every other Cosmos component
    client = ctx.port(ApiPortName.sync_cosmos_client, account=ctx.store_settings().cosmos_account)

    async def close() -> None:
        close_sync = getattr(client, "close", None)
        if callable(close_sync):
            close_sync()

    ctx.on_shutdown(close)
    return ctx.port(PortName.price_snapshot_store, client=client)


def _plane(
    ctx: BuildContext,
) -> tuple[PlatformAdminPlane, DomainRegistry, AdminConfigRepository, PriceSnapshotStore]:
    cloud = ctx.settings.cloud_profile.cloud.value
    repository = _repository(ctx)
    registry = DomainRegistry(repository)
    prices = _price_store(ctx)
    admin = PlatformAdmin(
        domains=DomainAdmin(repository, cloud=cloud),  # type: ignore[arg-type]
        registry=registry,
        budgets=BudgetAdmin(repository, registry),
        price_sheets=PriceSheetAdmin(
            prices,
            cloud=cloud,  # type: ignore[arg-type]
            allow_synthetic=ctx.settings.env == "local",
        ),
        review_policy=ReviewPolicyAdmin(repository),
    )
    plane = PlatformAdminPlane(admin=admin, audit=lambda: ctx.maybe_shared(AUDIT_REPOSITORY))
    return plane, registry, repository, prices


def _load_review_policy(ctx: BuildContext, repository: AdminConfigRepository) -> None:
    registry = ctx.maybe_shared(REVIEW_POLICIES)
    try:
        customer = ctx.auth_settings().resolved_customer_id(ctx.settings.env)
    except ComponentUnavailableError:
        return
    if registry is None or customer is None:
        return

    async def load() -> None:
        try:
            applied = await registry.load_from(repository, customer)
        except Exception as exc:
            _log.warning(
                "stored review policy not loaded",
                extra={
                    "event": "admin_platform.review_policy_unloaded",
                    "error": type(exc).__name__,
                },
            )
            return
        _log.info(
            "review policy resolved",
            extra={"event": "admin_platform.review_policy_loaded", "stored": applied},
        )

    ctx.on_startup(load)


def build(ctx: BuildContext) -> None:
    configure_admin_platform(ctx.app, None)
    ctx.app.state.price_snapshot_store = None
    try:
        plane, registry, repository, prices = _plane(ctx)
    except ComponentUnavailableError as exc:
        _log.warning("component admin_platform disabled: %s", exc.reason)
        ctx.disabled("admin_platform")
        return
    configure_admin_platform(ctx.app, plane)
    ctx.app.state.price_snapshot_store = prices  # dashboards read the synthetic flag
    ctx.publish(DOMAIN_REGISTRY, registry)
    _load_review_policy(ctx, repository)
    ctx.ok("admin_platform")


BUILDER: Final = BuilderSpec("admin_platform", COMPONENTS, build)
