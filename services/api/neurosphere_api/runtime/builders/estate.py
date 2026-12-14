"""Estate coverage builder (PRP-117 item 4): installs ``app.state.estate_coverage``.

Component ``admin_coverage`` is OPTIONAL and never blocks readiness: without a status store the
route answers 503 ``admin_coverage_unconfigured``.

* Cosmos configured: ``CosmosConnectorStatusRepository`` on the ONE shared Cosmos client, in the
  ``NS_STORE_DATABASE`` database, container ``connector_status`` (in the stores registry;
  builders never create containers).
* No Cosmos and ``NS_ENV=local``: the in-memory twin (sandbox and tests only; empty, so the page
  lists the installed connectors as not configured).
* Connector configs (id, kind, enabled, interval only; ACTIVE ones): ``backend(
  "estate_config_lister")`` (a ``ConfigLister``) wins, else ``backend("admin_config_repository")``,
  else the admin config store ``admin_connectors`` uses (in-memory under ``NS_ENV=local`` with no
  Cosmos). A config store that is down at request time is a 503, never a fallback to statuses.
* Otherwise: ``disabled`` with a logged reason code (``cosmos_unconfigured`` or
  ``platform_backend_missing`` on a target with no backend).

Test fake: ``ctx.overrides.backend("estate_status_repository")`` (a ``ConnectorStatusRepository``).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Final

from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.admin import AdminConfigRepository, InMemoryAdminConfigRepository
from neurosphere_core.admin.estate import (
    ConnectorStatusRepository,
    InMemoryConnectorLeaseStore,
    InMemoryConnectorStatusRepository,
)
from neurosphere_core.auth.scope import InMemoryPolicyRepository
from neurosphere_core.platform.registry import PortName

from neurosphere_api.admin.sources.coverage import CoveragePlane, configure_coverage
from neurosphere_api.admin.sources.coverage.service import ConfigLister, CoverageConfig
from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import BuildContext, BuilderSpec, ComponentUnavailableError

__all__ = ["BUILDER", "COMPONENTS", "build"]

COMPONENTS: Final = ("admin_coverage",)
_COMPONENT: Final = "admin_coverage"
_CONNECTOR_KIND: Final = "connector_config"
_MAX_CONFIGS: Final = 200
_INTERVAL_KEY: Final = "interval_seconds"

_log = logging.getLogger("neurosphere_api.runtime")


def _statuses(ctx: BuildContext) -> ConnectorStatusRepository:
    override = ctx.overrides.backend("estate_status_repository")
    if override is not None:
        if not isinstance(override, ConnectorStatusRepository):
            raise ComponentUnavailableError("estate_status_override_invalid")
        return override
    try:
        return ctx.port(ApiPortName.estate_status_store)
    except ComponentUnavailableError as exc:
        if ctx.settings.env != "local" or exc.reason == "platform_backend_missing":
            raise
        return InMemoryConnectorStatusRepository(InMemoryConnectorLeaseStore())


def _config_repository(ctx: BuildContext) -> AdminConfigRepository:
    cloud = ctx.settings.cloud_profile.cloud.value
    override = ctx.overrides.backend("admin_config_repository")
    if override is not None:
        if not isinstance(override, AdminConfigRepository):
            raise ComponentUnavailableError("admin_config_override_invalid")
        return override
    if isinstance(ctx.overrides.policy_repository, InMemoryPolicyRepository):
        return InMemoryAdminConfigRepository(cloud=cloud)  # type: ignore[arg-type]
    try:
        return ctx.port(PortName.admin_config_store, cloud=cloud)
    except ComponentUnavailableError as exc:
        if ctx.settings.env != "local" or exc.reason == "platform_backend_missing":
            raise
        return InMemoryAdminConfigRepository(cloud=cloud)  # type: ignore[arg-type]


def _interval(config: ConnectorConfig) -> int | None:
    raw = config.settings.get(_INTERVAL_KEY)
    value = getattr(raw, "root", raw)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _lister(repository: AdminConfigRepository) -> ConfigLister:
    async def configs(customer_id: str) -> Sequence[CoverageConfig]:
        # Active documents only: a retired config is kept for audit and never listed.
        documents = await repository.list_by_kind(customer_id, _CONNECTOR_KIND, limit=_MAX_CONFIGS)
        return [
            CoverageConfig(
                config_id=d.body.connector_id.root,
                kind=d.body.connector_kind,
                enabled=d.body.enabled,
                interval_seconds=_interval(d.body),
            )
            for d in documents
            if isinstance(d.body, ConnectorConfig)
        ]

    return configs


def _configs(ctx: BuildContext) -> ConfigLister:
    override = ctx.overrides.backend("estate_config_lister")
    if override is not None:
        if not callable(override):
            raise ComponentUnavailableError("estate_config_override_invalid")
        return override  # type: ignore[return-value]
    return _lister(_config_repository(ctx))


def build(ctx: BuildContext) -> None:
    configure_coverage(ctx.app, None)
    try:
        statuses = _statuses(ctx)
        configs = _configs(ctx)
    except ComponentUnavailableError as exc:
        _log.warning("component %s disabled: %s", _COMPONENT, exc.reason)
        ctx.disabled(_COMPONENT)
        return
    configure_coverage(ctx.app, CoveragePlane(statuses=statuses, configs=configs))
    ctx.ok(_COMPONENT)


BUILDER: Final = BuilderSpec("estate", COMPONENTS, build)
