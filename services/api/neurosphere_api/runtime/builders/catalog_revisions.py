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

It also publishes PRP-108's ``RegistrationCheck`` class as
``app.state.catalog_registration_factory`` so ``catalog/dependencies.py`` never imports
``neurosphere_core.catalog.approval``: that package reaches the platform-control and
interaction-content modules, and the catalog dependencies are reachable from the copilot
tool graph (``tests/security/interaction_access``).
"""

from __future__ import annotations

import logging
from typing import Any, Final

from neurosphere_core.catalog.revisions import (
    InMemoryRevisionStore,
    RevisionStore,
)

from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import BuildContext, BuilderSpec, ComponentUnavailableError

__all__ = [
    "BUILDER",
    "COMPONENTS",
    "REGISTRATION_FACTORY_ATTRIBUTE",
    "STATE_ATTRIBUTE",
    "build",
    "install_registration_factory",
]

COMPONENTS: Final = ("catalog_revisions",)
_COMPONENT: Final = "catalog_revisions"
STATE_ATTRIBUTE: Final = "catalog_revisions"
REGISTRATION_FACTORY_ATTRIBUTE: Final = "catalog_registration_factory"

_log = logging.getLogger("neurosphere_api.runtime")


def install_registration_factory(app: Any) -> None:
    """Publish ``RegistrationCheck`` on ``app.state`` for ``get_registration`` to construct."""
    from neurosphere_core.catalog.approval import RegistrationCheck

    setattr(app.state, REGISTRATION_FACTORY_ATTRIBUTE, RegistrationCheck)


def _store(ctx: BuildContext) -> RevisionStore:
    override = ctx.overrides.backend("catalog_revisions")
    if override is not None:
        if not isinstance(override, RevisionStore):
            raise ComponentUnavailableError("catalog_revisions_override_invalid")
        return override
    try:
        return ctx.port(ApiPortName.revision_store)
    except ComponentUnavailableError as exc:
        if ctx.settings.env != "local" or exc.reason == "platform_backend_missing":
            raise
        return InMemoryRevisionStore()


def build(ctx: BuildContext) -> None:
    install_registration_factory(ctx.app)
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
