"""Quarantine reader builder (PRP-79 item 3): installs ``app.state.quarantine_reader``.

Component ``quarantine_reader`` is OPTIONAL and never blocks readiness: unconfigured, the routes
answer 503 ``quarantine_unconfigured`` and the component is ``disabled`` with a logged reason code.

* ``NS_ENV=local``: Azurite through the blob connection string (the variable named by
  ``neurosphere_core.clients.factories.ENV_BLOB_CONNECTION_STRING``); none -> disabled.
* Otherwise managed identity on ``NS_QUARANTINE_STORAGE_ACCOUNT``; unset -> disabled.

Both go through the worker's ``create_quarantine_container`` (keys are refused outside local).
Test fake: ``ctx.overrides.backend("quarantine_container")`` (a ``BlobContainer``).
"""

from __future__ import annotations

import logging
from typing import Any, Final

from neurosphere_core.clients.factories import ENV_BLOB_CONNECTION_STRING
from pydantic import ValidationError

from neurosphere_api.admin.quarantine.reader import QuarantineListSettings, QuarantineReader
from neurosphere_api.runtime.builders import BuildContext, BuilderSpec

__all__ = ["BUILDER", "COMPONENTS", "STATE_ATTRIBUTE", "build"]

COMPONENTS: Final = ("quarantine_reader",)
_COMPONENT: Final = "quarantine_reader"
STATE_ATTRIBUTE: Final = "quarantine_reader"
_log = logging.getLogger("neurosphere_api.runtime")


def _disable(ctx: BuildContext, reason: str) -> None:
    _log.warning("component %s disabled: %s", _COMPONENT, reason)
    setattr(ctx.app.state, STATE_ATTRIBUTE, None)
    ctx.disabled(_COMPONENT)


def build(ctx: BuildContext) -> None:
    # Imported here, not at module level: no worker import (or cycle) at app import time.
    from neurosphere_workers.quarantine.blob import QuarantineSettings, create_quarantine_container

    try:
        conf = QuarantineSettings()
        listing = QuarantineListSettings()
    except ValidationError:
        _disable(ctx, "quarantine_settings_invalid")
        return
    if listing.max_blobs < 1:
        _disable(ctx, "quarantine_settings_invalid")
        return
    container: Any = ctx.overrides.backend("quarantine_container")
    if container is None:
        local = ctx.settings.env == "local"
        connection = ctx.environ.get(ENV_BLOB_CONNECTION_STRING) if local else None
        if (local and not connection) or (not local and not conf.storage_account):
            _disable(ctx, "quarantine_unconfigured")
            return
        container = create_quarantine_container(
            ctx.settings, lifetime=ctx.lifetime, quarantine=conf, connection_string=connection
        )
    setattr(
        ctx.app.state, STATE_ATTRIBUTE, QuarantineReader(container, max_blobs=listing.max_blobs)
    )
    ctx.ok(_COMPONENT)


BUILDER: Final = BuilderSpec("quarantine", COMPONENTS, build)
