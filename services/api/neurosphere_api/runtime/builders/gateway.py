"""Gateway plane builder (PRP-33 item 9): installs ``app.state.gateway_plane``.

``gateway_plane`` is OPTIONAL: a deployment that never registers a gateway still serves, and a
failure here is reported by reason code without touching any other component (the routes keep
answering 503 ``gateway_plane_unconfigured``).

* Store: ``NS_GATEWAY_STORE=memory`` (only under ``NS_ENV=local``) is in-memory; ``auto`` and
  ``cosmos`` (even under local) use the ``CosmosGatewayStore`` on the ONE shared Cosmos client
  (``ctx.cosmos_client()``) in the ``NS_STORE_DATABASE`` database, container
  ``NS_GATEWAY_COSMOS_CONTAINER`` (default ``gateways``). The container is in the
  ``neurosphere_core.stores`` registry: ``ensure_local_containers`` creates it under local and
  Bicep (``cosmos-containers.json``) elsewhere.
* ARM: ``neurosphere_core.clients.arm_client`` bound to the deployment cloud, with an aio
  ``DefaultAzureCredential`` (environment credential excluded outside local), closed at shutdown.
* Audit: the ``AUDIT_REPOSITORY`` the data builder published (the one the action plane audits to).
* APIM apply records (PRP-34 item 10): ``app.state.apim_apply_records``, the read side of the
  APIM connector's durable apply records, so recording a Grant publication captures which
  resources it ``created`` (without it ownership is ``unrecorded`` and an unpublish is refused).
  With the Cosmos gateway store it is a ``CosmosApplyRecordLookup`` over the SAME client,
  database and container as the gateway store, partitioned per ``(customer, domain)`` exactly as
  the executor worker writes them (``neurosphere_workers.actions.apim.apim_record_store``); with
  the in-memory store it is an in-memory lookup.

Test fakes: ``ctx.overrides.backend("gateway_store")`` (a ``GatewayStore``),
``backend("gateway_arm_factory")`` (a ``Callable[[CloudProfile], httpx.AsyncClient]``) and
``backend("apim_apply_records")`` (an ``ApplyRecordLookup``).
"""

from __future__ import annotations

import logging
from typing import Final

import httpx
from neurosphere_core.clients import arm_client
from neurosphere_core.cloud import CloudProfile
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.gateway import GatewayStore, InMemoryGatewayStore
from neurosphere_core.platform.registry import PortName
from neurosphere_workers.publication import ApplyRecordLookup, InMemoryApplyRecordLookup
from pydantic import ValidationError

from neurosphere_api.catalog.grant_publish import APPLY_RECORDS_STATE
from neurosphere_api.gateway import GatewayPlane, GatewaySettings, configure_gateway_plane
from neurosphere_api.gateway.dependencies import ArmFactory
from neurosphere_api.gateway.settings import resolve_store_kind
from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import (
    AUDIT_REPOSITORY,
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
)

__all__ = ["BUILDER", "COMPONENTS", "STORE_DURABLE_STATE", "build"]

COMPONENTS: Final = ("gateway_plane",)
#: ``app.state`` flag: the plane's store is the durable (port-built) one, not an override or a twin.
STORE_DURABLE_STATE: Final = "gateway_store_durable"

_log = logging.getLogger("neurosphere_api.runtime")


def _settings(ctx: BuildContext) -> GatewaySettings:
    try:
        return GatewaySettings.from_env(ctx.environ)
    except (ValidationError, InvalidSchemaError):
        raise ComponentUnavailableError("gateway_settings_invalid") from None


def _store(ctx: BuildContext, gateway: GatewaySettings) -> tuple[GatewayStore, bool]:
    """The store and whether it is the durable (port-built) one."""
    override = ctx.overrides.backend("gateway_store")
    if override is not None:
        if not isinstance(override, GatewayStore):
            raise ComponentUnavailableError("gateway_store_override_invalid")
        return override, False
    try:
        kind = resolve_store_kind(ctx.settings, gateway)
    except InvalidSchemaError:
        raise ComponentUnavailableError("gateway_settings_invalid") from None
    if kind == "memory":
        return InMemoryGatewayStore(), False
    return ctx.port(PortName.gateway_store, container=gateway.cosmos_container), True


def _arm_factory(ctx: BuildContext) -> ArmFactory:
    override = ctx.overrides.backend("gateway_arm_factory")
    if override is not None:
        if not callable(override):
            raise ComponentUnavailableError("gateway_arm_override_invalid")
        return override  # type: ignore[return-value]
    credential = ctx.port(
        ApiPortName.credential,
        authority=ctx.settings.cloud_profile.login_host,
        exclude_environment_credential=ctx.settings.env != "local",
    )
    ctx.on_shutdown(credential.close)

    def factory(profile: CloudProfile) -> httpx.AsyncClient:
        return arm_client(profile, credential)

    return factory


def _apply_records(
    ctx: BuildContext, gateway: GatewaySettings, *, durable: bool
) -> ApplyRecordLookup:
    """The apply-record lookup bound to the same place as the store (module docstring)."""
    override = ctx.overrides.backend("apim_apply_records")
    if override is not None:
        if not isinstance(override, ApplyRecordLookup):
            raise ComponentUnavailableError("apim_apply_records_override_invalid")
        return override
    if not durable:
        return InMemoryApplyRecordLookup()
    return ctx.port(ApiPortName.apply_record_lookup, container=gateway.cosmos_container)


def _install(ctx: BuildContext) -> None:
    gateway = _settings(ctx)
    audit = ctx.shared(AUDIT_REPOSITORY)
    store, durable = _store(ctx, gateway)
    records = _apply_records(ctx, gateway, durable=durable)
    plane = GatewayPlane(store=store, audit=audit, arm_factory=_arm_factory(ctx), settings=gateway)
    configure_gateway_plane(ctx.app, plane)
    setattr(ctx.app.state, APPLY_RECORDS_STATE, records)
    setattr(ctx.app.state, STORE_DURABLE_STATE, durable)


def build(ctx: BuildContext) -> None:
    try:
        ctx.attempt("gateway_plane", lambda: _install(ctx))
    except Exception as exc:
        _log.error("gateway plane build raised %s", type(exc).__name__)
        ctx.failed("gateway_plane", "gateway_build_error")


BUILDER: Final = BuilderSpec("gateway", COMPONENTS, build)
