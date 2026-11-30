"""Catalog revision store builder (PRP-76 item 2): installs ``app.state.catalog_revisions``.

Component ``catalog_revisions`` is OPTIONAL and never blocks readiness: without a revision store
the catalog service writes no revisions (entity writes are unchanged) and the history routes
answer 503 ``revisions_unconfigured``.

* Cosmos configured: ``CosmosRevisionStore`` on the ONE shared Cosmos client, in the
  ``NS_STORE_DATABASE`` database, container ``catalog_revisions`` (in the stores
  registry; builders never create containers).
* No Cosmos and ``NS_ENV=local``: the in-memory store (sandbox and tests only).
* Otherwise: ``disabled`` with a logged reason code (``cosmos_unconfigured``).

Test fake: ``ctx.overrides.backend("catalog_revisions")`` (a ``RevisionStore``).
"""

from __future__ import annotations

import logging
from typing import Final

from neurosphere_core.catalog.revisions import (
    CosmosRevisionStore,
    InMemoryRevisionStore,
    RevisionStore,
)

from neurosphere_api.runtime.builders import BuildContext, BuilderSpec, ComponentUnavailableError

__all__ = ["BUILDER", "COMPONENTS", "STATE_ATTRIBUTE", "build"]

COMPONENTS: Final = ("catalog_revisions",)
_COMPONENT: Final = "catalog_revisions"
STATE_ATTRIBUTE: Final = "catalog_revisions"

_log = logging.getLogger("neurosphere_api.runtime")


def _store(ctx: BuildContext) -> RevisionStore:
    override = ctx.overrides.backend("catalog_revisions")
    if override is not None:
        if not isinstance(override, RevisionStore):
            raise ComponentUnavailableError("catalog_revisions_override_invalid")
        return override
    try:
        client = ctx.cosmos_client()
    except ComponentUnavailableError:
        if ctx.settings.env != "local":
            raise
        return InMemoryRevisionStore()
    return CosmosRevisionStore.from_client(client, database=ctx.store_settings().database)


def build(ctx: BuildContext) -> None:
    setattr(ctx.app.state, STATE_ATTRIBUTE, None)
    try:
        store = _store(ctx)
    except ComponentUnavailableError as exc:
        _log.warning("component %s disabled: %s", _COMPONENT, exc.reason)
        ctx.disabled(_COMPONENT)
        return
    setattr(ctx.app.state, STATE_ATTRIBUTE, store)
    ctx.ok(_COMPONENT)


BUILDER: Final = BuilderSpec("catalog_revisions", COMPONENTS, build)
