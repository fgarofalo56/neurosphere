"""Estate coverage builder (PRP-117 item 4): installs ``app.state.estate_coverage``.

Component ``admin_coverage`` is OPTIONAL and never blocks readiness: without a status store the
route answers 503 ``admin_coverage_unconfigured``.

* Cosmos configured: ``CosmosConnectorStatusRepository`` on the ONE shared Cosmos client, in the
  ``NS_STORE_DATABASE`` database, container ``connector_status`` (in the stores registry;
  builders never create containers).
* No Cosmos and ``NS_ENV=local``: the in-memory twin (sandbox and tests only; empty, so the page
  lists the installed connectors as not configured).
* Otherwise: ``disabled`` with a logged reason code (``cosmos_unconfigured`` or
  ``platform_backend_missing`` on a target with no backend).

Test fake: ``ctx.overrides.backend("estate_status_repository")`` (a ``ConnectorStatusRepository``).
"""

from __future__ import annotations

import logging
from typing import Final

from neurosphere_core.admin.estate import (
    ConnectorStatusRepository,
    InMemoryConnectorLeaseStore,
    InMemoryConnectorStatusRepository,
)

from neurosphere_api.admin.sources.coverage import CoveragePlane, configure_coverage
from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import BuildContext, BuilderSpec, ComponentUnavailableError

__all__ = ["BUILDER", "COMPONENTS", "build"]

COMPONENTS: Final = ("admin_coverage",)
_COMPONENT: Final = "admin_coverage"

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


def build(ctx: BuildContext) -> None:
    configure_coverage(ctx.app, None)
    try:
        statuses = _statuses(ctx)
    except ComponentUnavailableError as exc:
        _log.warning("component %s disabled: %s", _COMPONENT, exc.reason)
        ctx.disabled(_COMPONENT)
        return
    configure_coverage(ctx.app, CoveragePlane(statuses=statuses))
    ctx.ok(_COMPONENT)


BUILDER: Final = BuilderSpec("estate", COMPONENTS, build)
