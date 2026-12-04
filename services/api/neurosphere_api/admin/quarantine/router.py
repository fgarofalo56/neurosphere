"""Quarantine read routes, mounted at ``/api/v1/admin/quarantine`` (PRP-79 item 3).

| Method | Path          | Notes                                                              |
|--------|---------------|--------------------------------------------------------------------|
| GET    | ``/``         | bounded page; ``reason``, ``date``, ``limit``, ``cursor``          |
| GET    | ``/{doc_id}`` | the record (body-free payload, or its hash and size)               |

Both need customer-level ``config.manage`` (``require_customer_control``; a miss is 403 with a
denial record). A caller sees records whose ``customer_id`` is theirs or null. Another customer's
record is 404, the same answer as a missing one. ``doc_id`` and ``cursor`` are validated against
the strict doc id pattern before any storage call. No reader configured: 503
``quarantine_unconfigured``. Replay stays the CLI; there is no write route.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Query, Request
from neurosphere_core.auth.scope import Permission
from neurosphere_core.errors import DependencyTransientError, NotFoundError
from neurosphere_core.scope import IdentityScope
from neurosphere_workers.ingestion.reasons import QuarantineReason

from neurosphere_api.actions.customer_control import require_customer_control
from neurosphere_api.admin.quarantine.models import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    QuarantinePageView,
    QuarantineRecordView,
    item_view,
    record_view,
)
from neurosphere_api.admin.quarantine.reader import DOC_ID_PATTERN, QuarantineReader
from neurosphere_api.routers import RouterRegistry

__all__ = ["PREFIX", "STATE_ATTRIBUTE", "build_router", "register"]

PREFIX: Final = "/api/v1/admin/quarantine"
STATE_ATTRIBUTE: Final = "quarantine_reader"
QUARANTINE_UNCONFIGURED: Final = "quarantine_unconfigured"
QUARANTINE_NOT_FOUND: Final = "quarantine_record_not_found"

ControlScope = Annotated[IdentityScope, Depends(require_customer_control(Permission.CONFIG_MANAGE))]
DocIdPath = Annotated[str, Path(pattern=DOC_ID_PATTERN)]
CursorParam = Annotated[str | None, Query(pattern=DOC_ID_PATTERN)]
DateParam = Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")]


def get_reader(request: Request, scope: ControlScope) -> QuarantineReader:
    # ``scope`` first: an unauthorized caller gets 403, never the configuration state.
    reader = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if not isinstance(reader, QuarantineReader):
        raise DependencyTransientError(
            "the quarantine store is not configured", reason=QUARANTINE_UNCONFIGURED
        )
    return reader


Reader = Annotated[QuarantineReader, Depends(get_reader)]


def build_router() -> APIRouter:
    router = APIRouter(tags=["admin-quarantine"])

    @router.get("", response_model=QuarantinePageView)
    async def list_quarantine(
        scope: ControlScope,
        reader: Reader,
        reason: QuarantineReason | None = None,
        date: DateParam = None,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
        cursor: CursorParam = None,
    ) -> QuarantinePageView:
        page = await reader.page(
            customer_id=scope.customer_id, reason=reason, date=date, limit=limit, cursor=cursor
        )
        return QuarantinePageView(
            items=[item_view(record, replayed) for record, replayed in page.records],
            next_cursor=page.next_cursor,
            truncated=page.truncated,
        )

    @router.get("/{doc_id}", response_model=QuarantineRecordView)
    async def get_quarantine_record(
        doc_id: DocIdPath, scope: ControlScope, reader: Reader
    ) -> QuarantineRecordView:
        found = await reader.get(doc_id, customer_id=scope.customer_id)
        if found is None:
            raise NotFoundError("quarantine record not found", reason=QUARANTINE_NOT_FOUND)
        return record_view(*found)

    return router


def register(registry: RouterRegistry) -> None:
    """Router-registry hook (see ``neurosphere_api/routers.py``)."""
    registry.register(PREFIX, build_router())
