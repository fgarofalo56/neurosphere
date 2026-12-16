"""Ingestion health for the system status and first-run checklist (issue #540).

The component registry says whether the API composed; it cannot say whether the workers that fill
it are running. This reads the stored connector run statuses the admin sources view already
reads (``neurosphere_api.sources_status``) and reduces them to one of three states:

* ``failing``: the latest run of any connector failed (reason: that run's reason code);
* ``no_data``: no connector has ever succeeded (reason ``no_successful_run``, or
  ``source_status_unavailable`` when the statuses cannot be read);
* ``ok``: otherwise.

The result carries a state and a reason code only: never an id, a host or a name. It informs the
admin view and the checklist; it never touches ``/readyz``, so a failing source cannot take the
API out of rotation.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from typing import Final, Literal

from fastapi import Request
from neurosphere_core.errors import NeuroSphereError
from neurosphere_core.scope import IdentityScope
from neurosphere_core.sources_status import ConnectorSummary
from pydantic import BaseModel, ConfigDict

from neurosphere_api.sources_status.service import SourceStatusPlane, read_summary

__all__ = ["IngestionHealth", "derive_ingestion", "read_ingestion"]

_log = logging.getLogger("neurosphere_api.admin.system")
_CODE: Final = re.compile(r"^[a-z][a-z0-9_.:=-]{0,127}$")
RUN_FAILED: Final = "run_failed"
NO_SUCCESSFUL_RUN: Final = "no_successful_run"
UNAVAILABLE: Final = "source_status_unavailable"


class IngestionHealth(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    state: Literal["ok", "no_data", "failing"]
    #: A reason code; ``None`` when ``state`` is ``ok``.
    reason: str | None


def _code(reason: str | None) -> str:
    return reason if reason is not None and _CODE.fullmatch(reason) else RUN_FAILED


def derive_ingestion(connectors: Iterable[ConnectorSummary]) -> IngestionHealth:
    rows = list(connectors)
    failed = [c for c in rows if c.state == "failed"]
    if failed:
        return IngestionHealth(state="failing", reason=_code(failed[0].reason))
    if not any(c.last_success_at is not None for c in rows):
        return IngestionHealth(state="no_data", reason=NO_SUCCESSFUL_RUN)
    return IngestionHealth(state="ok", reason=None)


async def read_ingestion(request: Request, scope: IdentityScope) -> IngestionHealth:
    """Never raises: an unreadable status store is reported, not propagated."""
    plane = getattr(request.app.state, "source_status", None)
    if not isinstance(plane, SourceStatusPlane):
        return IngestionHealth(state="no_data", reason=UNAVAILABLE)
    try:
        summary = await read_summary(request, scope, plane)
    except NeuroSphereError as exc:
        _log.warning(
            "ingestion health unavailable",
            extra={"event": "admin.system_ingestion_unavailable", "error": type(exc).__name__},
        )
        return IngestionHealth(state="no_data", reason=UNAVAILABLE)
    return derive_ingestion(summary.connectors)
