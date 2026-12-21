"""Write-target settings and API composition (PRP-35 item 4; issue #132).

The API's ``WriteTargetRegistry`` holds the SAME connectors the executor worker registers, built
by the SAME code (``neurosphere_workers.runtime.factories.register_write_targets``) from the SAME
settings, so a dry run in the API plans against exactly what the worker would change. The API
only ever calls ``dry_run`` (``neurosphere_api.actions.dependencies``); apply, verify and rollback
happen in the executor worker. A real model swap therefore always goes through the action
executor, never through catalog metadata.

Settings (no secret in any of them; the credential is the workload identity through
``DefaultAzureCredential``, created only when a target is enabled and closed with the
composition lifetime):

=============================  ==============================================================
``NS_FOUNDRY_ENABLED``         ``true`` to register ``foundry-model-swap`` (default off)
``NS_FOUNDRY_SUBSCRIPTION_ID`` the Azure AI Services (Foundry) account's subscription (GUID)
``NS_FOUNDRY_RESOURCE_GROUP``  its resource group
``NS_FOUNDRY_ACCOUNT``         the account name
``NS_FOUNDRY_LOCATION``        its region (``eastus2``), for the Models - List read
``NS_APIM_ENABLED``            ``true`` to register ``apim-gateway`` (default off)
``NS_APIM_GATEWAY_ID``         the registered gateway's id (``gw-<32 hex>``)
``NS_APIM_DOMAIN_ID``          the domain the gateway is registered in
=============================  ==============================================================

The Foundry account's cloud is the deployment's ``NS_CLOUD``; the APIM gateway's cloud is its
registration's and must equal the deployment's. Government accounts/gateways, a missing
``deployments/write`` permission and anything else that yields the ADVISORY connector are
skipped with a logged reason code and never registered.

Limit: with env settings, one Foundry account and one APIM gateway per deployment (a second is
skipped, ``write_target_duplicate``; first wins). PRP-54: with ``NS_WRITE_TARGETS_FROM_STORE=true``
and at least one stored ``write_targets`` entry, the stored entries define the targets instead
(env ignored); each APIM entry is registered under its gateway's domain, so one registry holds
several gateways and an intent reaches the one in its own domain. A second entry in one domain
is refused (``write_target_duplicate_domain``).

Timing: the Foundry factory reads ARM permissions and the APIM one reads the gateway registry, so
both run in a STARTUP hook (builders do no network I/O). The registry object installed on
``app.state`` is filled in place before the app serves. A failure there (ARM or the registry
unreachable) is logged by type and leaves that target out: its intents stay advisory in the API
(validation reports "no supported write connector"), never a pretend success.

Test seams (``ctx.overrides.backend``): ``write_target_seams`` (a ``WriteTargetSeams``: fake
credential, Foundry HTTP client, APIM ARM, APIM apply records) and ``gateway_store`` (the gateway
registry, same name the gateway builder honours). Without a ``gateway_store`` override the store
is the one the gateway builder installed (``app.state.gateway_plane.store``).

Platform control (PRP-108): ``NS_PLATFORM_CONTROL_ENABLED`` (default ``true``; ``false`` leaves
the five governance kinds advisory, "no supported write connector") registers the SAME
``platform-control`` connector the executor worker runs, through the same
``register_write_targets(..., platform_control=...)``. Its stores are the API's own, read at
startup from what the other builders installed, never duplicated:

* definitions, bindings, ``PolicyLifecycle`` and the audit repository: the governance builder's
  plane (``app.state.governance_policy``); without it (``NS_GOVPOLICY_ENABLED=false`` or not
  built) nothing is registered and the kinds stay advisory;
* capture policies: the interactions builder's store when capture is on, else the
  ``interaction_capture_policy_store`` override, else the Cosmos
  ``interaction_capture_policies`` container on the shared client (none: not registered);
* the catalog repository (``CATALOG_REPOSITORY``) and the deployment's cloud;
* scope: the EXECUTOR's derived workload scope (the composed ``SCOPE_DERIVER`` over
  ``NS_WORKER_OBJECT_ID``), so the plan is the one the worker would apply. Unset, every dry run
  is refused ``worker_scope_unavailable`` (never planned under anyone else's scope);
* prior-state snapshots: a plan-only store that refuses every call (the API never applies).

Overrides: ``platform_control_stores`` (a whole ``PlatformControlStores``) and
``platform_control_scopes`` (the executor ``ScopeProvider``).

Ticketing (PRP-133): ``NS_TICKETS_GITHUB_ENABLED=true`` (with ``_REPOSITORY``, ``_HOST``,
``_ENTERPRISE_SERVER`` and ``_CREDENTIAL_URI``) registers the ``github-issues`` connector through
the same ``register_write_targets``; the API only dry-runs it.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Final, cast

from neurosphere_connector.write import WriteTargetRegistry
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.errors import CapabilityUnavailableError, ForbiddenError
from neurosphere_core.gateway import (
    GatewayRegistration,
    GatewayStore,
    InMemoryGatewayRecordStore,
)
from neurosphere_core.interactions import (
    DEFAULT_CAPTURE_POLICY_CONTAINER,
    CapturePolicyStore,
)
from neurosphere_core.scope import IdentityScope
from neurosphere_workers.actions.apim import ApplyRecord, ApplyRecords
from neurosphere_workers.actions.platform_control import (
    WORKER_SCOPE_UNAVAILABLE,
    PlatformControlStores,
    load_platform_control_settings,
)
from neurosphere_workers.projections.catalog import WorkloadScopeProvider
from neurosphere_workers.publication.recorder import ScopeProvider
from neurosphere_workers.runtime.factories import (
    SUPPORTED_WRITE_CONNECTORS,
    WriteTargetEntry,
    WriteTargetSeams,
    WriteTargetSources,
    load_write_target_settings,
    load_write_targets_from_store_settings,
    register_write_targets,
    write_target_entries,
)
from neurosphere_workers.runtime.identity import EnvClaimsSource
from neurosphere_workers.runtime.settings import (
    ApimWriteSettings,
    FoundryWriteSettings,
    WorkerSettings,
)
from pydantic import ValidationError

from neurosphere_api.actions.dependencies import GATEWAY_PLANE_STATE
from neurosphere_api.gateway import GatewaySettings
from neurosphere_api.gateway.settings import resolve_store_kind
from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import (
    CATALOG_REPOSITORY,
    SCOPE_DERIVER,
    BuildContext,
    ComponentUnavailableError,
)

__all__ = [
    "SUPPORTED_WRITE_CONNECTORS",
    "ApimWriteSettings",
    "FoundryWriteSettings",
    "WriteTargetSeams",
    "configure_write_targets",
]

_log = logging.getLogger("neurosphere_api.runtime")

_SEAMS: Final = "write_target_seams"
_GATEWAY_STORE: Final = "gateway_store"
_PC_STORES: Final = "platform_control_stores"
_PC_SCOPES: Final = "platform_control_scopes"
#: Same override name the interactions builder honours for its capture policy store.
_CAPTURE_STORE: Final = "interaction_capture_policy_store"
#: The API plans only; a snapshot read or write here would mean it applied something.
PLAN_ONLY: Final = "platform_control_plan_only"


def _seams(ctx: BuildContext) -> WriteTargetSeams | None:
    value = ctx.overrides.backend(_SEAMS)
    if value is None:
        return None
    if not isinstance(value, WriteTargetSeams):
        raise ComponentUnavailableError(f"{_SEAMS}_invalid")
    return value


def _gateway_store(ctx: BuildContext) -> GatewayStore | None:
    """The gateway registry: the override, else the gateway builder's (read at startup)."""
    override = ctx.overrides.backend(_GATEWAY_STORE)
    if isinstance(override, GatewayStore):
        return override
    plane: Any = getattr(ctx.app.state, GATEWAY_PLANE_STATE, None)
    store = getattr(plane, "store", None)
    return store if isinstance(store, GatewayStore) else None


def _records_for(ctx: BuildContext, store: GatewayStore | None) -> Any:
    """Apply records bound to the same place as ``store`` (as the executor worker writes them)."""

    def records_for(registration: GatewayRegistration) -> ApplyRecords:
        plane: Any = getattr(ctx.app.state, GATEWAY_PLANE_STATE, None)
        gateway_settings = getattr(plane, "settings", None)
        # The gateway builder's rule: no store override and a non-memory kind is the durable store.
        durable = (
            isinstance(gateway_settings, GatewaySettings)
            and ctx.overrides.backend(_GATEWAY_STORE) is None
            and resolve_store_kind(ctx.settings, gateway_settings) != "memory"
        )
        if durable and store is not None and store is getattr(plane, "store", None):
            container = getattr(gateway_settings, "cosmos_container", None)
            extra: dict[str, Any] = {} if not container else {"container": str(container)}
            return ctx.port(ApiPortName.apim_record_store, registration=registration, **extra)
        return InMemoryGatewayRecordStore(ApplyRecord)

    return records_for


# -- platform control (PRP-108) -----------------------------------------------------------------


class _PlanOnlySnapshots:
    """Prior-state store of the API's connector: the API plans, it never applies, so it never
    records or reads a snapshot (the worker's Cosmos store does). Every call is refused."""

    async def put(self, customer_id: str, key: str, payload: Mapping[str, Any]) -> None:
        raise CapabilityUnavailableError(PLAN_ONLY, "the API never applies a platform change")

    async def get(self, customer_id: str, key: str) -> Mapping[str, Any] | None:
        raise CapabilityUnavailableError(PLAN_ONLY, "the API never applies a platform change")


class _NoExecutorScope:
    """The executor's identity is not configured here: refuse the plan (a definite no, never a
    plan under another principal's scope and never a 503 retry loop)."""

    async def get(self) -> IdentityScope:
        raise ForbiddenError(
            "the executor's workload identity is not configured in the API",
            reason=WORKER_SCOPE_UNAVAILABLE,
        )


def _skip_platform_control(reason: str) -> None:
    _log.warning(
        "write target not registered: platform_control (%s)",
        reason,
        extra={"event": "write_target.skipped", "target": "platform_control", "reason": reason},
    )


def _executor_scopes(ctx: BuildContext) -> ScopeProvider:
    """The worker's derived scope (``NS_WORKER_OBJECT_ID`` through the composed deriver)."""
    override = ctx.overrides.backend(_PC_SCOPES)
    if override is not None:
        if not callable(getattr(override, "get", None)):
            raise ComponentUnavailableError(f"{_PC_SCOPES}_invalid")
        return cast(ScopeProvider, override)
    deriver = ctx.maybe_shared(SCOPE_DERIVER)
    try:
        object_id = WorkerSettings().object_id
    except ValidationError:
        object_id = None
    if deriver is None or object_id is None:
        _log.warning(
            "platform-control dry runs refused: executor identity unset (%s)",
            WORKER_SCOPE_UNAVAILABLE,
        )
        return _NoExecutorScope()
    claims = EnvClaimsSource(ctx.settings, tenant_id=deriver.config.tenant_id, object_id=object_id)
    return WorkloadScopeProvider(deriver, claims)


def _capture_policy_store(ctx: BuildContext) -> CapturePolicyStore | None:
    # Imported here: the interactions builder module pulls in the ingest edge (import cost and
    # cycles); only its app.state attribute name is needed.
    from neurosphere_api.runtime.builders.interactions import STATE_POLICY_STORE

    installed = getattr(ctx.app.state, STATE_POLICY_STORE, None)
    if isinstance(installed, CapturePolicyStore):
        return installed
    override = ctx.overrides.backend(_CAPTURE_STORE)
    if override is not None:
        return override if isinstance(override, CapturePolicyStore) else None
    try:
        return ctx.port(
            ApiPortName.capture_policy_store, container=DEFAULT_CAPTURE_POLICY_CONTAINER
        )
    except ComponentUnavailableError:
        return None


def _platform_control_stores(ctx: BuildContext) -> PlatformControlStores | None:
    """The API's platform-control stores, read at STARTUP (every builder has run); ``None``
    with a logged reason when a piece is missing (the kinds then stay advisory)."""
    override = ctx.overrides.backend(_PC_STORES)
    if override is not None:
        if not isinstance(override, PlatformControlStores):
            _skip_platform_control(f"{_PC_STORES}_invalid")
            return None
        return override
    # Imported here: the governance policy package imports its router (and the action plane).
    from neurosphere_api.governance.policy.deps import STATE_ATTRIBUTE, GovernancePolicyPlane

    plane = getattr(ctx.app.state, STATE_ATTRIBUTE, None)
    if not isinstance(plane, GovernancePolicyPlane):
        _skip_platform_control("platform_control_governance_unavailable")
        return None
    catalog = ctx.maybe_shared(CATALOG_REPOSITORY)
    if not isinstance(catalog, CatalogRepository):
        _skip_platform_control("platform_control_catalog_unavailable")
        return None
    capture = _capture_policy_store(ctx)
    if capture is None:
        _skip_platform_control("platform_control_capture_store_unavailable")
        return None
    try:
        scopes = _executor_scopes(ctx)
    except ComponentUnavailableError as exc:
        _skip_platform_control(exc.reason)
        return None
    return PlatformControlStores(
        policies=plane.policies,
        bindings=plane.bindings,
        lifecycle=plane.lifecycle,
        capture_policies=capture,
        catalog=catalog,
        snapshots=_PlanOnlySnapshots(),
        audit=plane.audit,
        scopes=scopes,
        deployment_cloud=ctx.settings.cloud_profile.cloud.value,
    )


def _tickets_enabled() -> bool:
    """PRP-133: ``NS_TICKETS_GITHUB_ENABLED`` (a malformed value is logged and skipped by the
    registration itself, so here it only decides whether the startup hook runs)."""
    from neurosphere_core.incidents.ticketing.settings import load_tickets_settings

    try:
        return load_tickets_settings().enabled
    except ValueError:
        return True


def configure_write_targets(ctx: BuildContext, registry: WriteTargetRegistry) -> None:
    """Fill ``registry`` at startup from ``NS_FOUNDRY_*``/``NS_APIM_*`` and, unless
    ``NS_PLATFORM_CONTROL_ENABLED=false``, the platform-control target (module docstring).

    Nothing enabled: no hook, no credential, the registry stays empty. Malformed settings fail
    the caller's component (``write_target_settings_invalid``,
    ``platform_control_settings_invalid``) at build time.
    """
    try:
        foundry, apim = load_write_target_settings()
        from_store = load_write_targets_from_store_settings().from_store
    except ValueError:
        raise ComponentUnavailableError("write_target_settings_invalid") from None
    try:
        platform_control = load_platform_control_settings().enabled
    except ValueError:
        raise ComponentUnavailableError("platform_control_settings_invalid") from None
    # PRP-54: behind NS_WRITE_TARGETS_FROM_STORE the stored entries (the snapshot loaded once
    # before the builders ran) define the targets when there is at least one; else env.
    entries: tuple[WriteTargetEntry, ...] = ()
    if from_store:
        # Imported here: ``admin.system.stored`` imports ``runtime.builders`` (import cycle).
        from neurosphere_api.admin.system.stored import STORED_SETTINGS

        snapshot = ctx.maybe_shared(STORED_SETTINGS)
        entries = write_target_entries(snapshot) if snapshot is not None else ()
        if not entries:
            _log.warning("write targets: no stored entries, using env (write_targets_store_empty)")
    if not entries and not (
        foundry.enabled or apim.enabled or platform_control or _tickets_enabled()
    ):
        return
    seams = _seams(ctx)
    settings = ctx.settings
    lifetime = ctx.lifetime

    async def register() -> None:
        wants_gateway = apim.enabled or any(e.target_kind == "apim" for e in entries)
        store = _gateway_store(ctx) if wants_gateway else None
        sources = WriteTargetSources(gateway_store=store, records_for=_records_for(ctx, store))
        try:
            stores = _platform_control_stores(ctx) if platform_control else None
        except Exception as exc:
            # Fail closed: the five kinds stay advisory; the external targets still register.
            _log.error("platform-control stores raised %s", type(exc).__name__)
            _skip_platform_control("platform_control_stores_unavailable")
            stores = None
        try:
            customer = ctx.auth_settings().resolved_customer_id(settings.env)
        except ComponentUnavailableError:
            customer = None
        try:
            names = await register_write_targets(
                registry,
                settings=settings,
                customer_id=customer,
                lifetime=lifetime,
                foundry=foundry,
                apim=apim,
                sources=sources,
                seams=seams,
                entries=entries,
                platform_control=stores,
            )
        except Exception as exc:
            # Fail closed: the target stays out (intents advisory), the action plane still serves.
            _log.error("write target registration raised %s", type(exc).__name__)
            if stores is None:
                return
            # An external target's infrastructure failure must not hide the platform-control
            # one (NeuroSphere's own state): same call, external targets off.
            names = await register_write_targets(
                registry,
                settings=settings,
                customer_id=customer,
                lifetime=lifetime,
                foundry=foundry.model_copy(update={"enabled": False}),
                apim=apim.model_copy(update={"enabled": False}),
                platform_control=stores,
            )
        _log.info("write targets registered: %s", ",".join(names) or "none")

    ctx.on_startup(register)
