"""Chargeback and showback routes (PRP-134 item 2), mounted at ``/api/v1/finops/chargeback``.

| Method | Path                                      | Permission      |
|--------|-------------------------------------------|-----------------|
| GET    | ``/domains/{domain}/cost-centers``        | ``data.read``   |
| GET    | ``/domains/{domain}/cost-centers/export`` | ``data.export`` |

Audit operations: ``finops.chargeback_read`` and ``finops.chargeback_export``.

The path ``{domain}`` is the addressed resource and the authorization TARGET: the permission is
checked on exactly that domain before the ledger is touched, so a caller without it learns nothing
about the domain (an unknown domain and a domain the caller cannot read answer the same 403 and
write the same denial record). ``customer_id`` comes only from the derived scope; there is no
customer or domain query parameter.

Query: ``from`` and ``to`` (inclusive dates; default the last 30 days; at most 366 days),
``currency`` (ISO 4217, default USD), ``mode`` (``showback`` default, or ``chargeback``). The
export adds ``format`` (``csv`` default, or ``json``).

The export is audited BEFORE the body is returned and fails closed when the audit store cannot take
the record. The record holds the domain, the format, the window, the mode, the currency, the row
count and the SHA-256 of the body (bound into the record's state digest), never an amount.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from datetime import date
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from neurosphere_core.aggregates import AggregateReader
from neurosphere_core.audit import (
    AuditContext,
    AuditRepository,
    build_allowed,
    domain_audit_chain_id,
    make_subject,
)
from neurosphere_core.auth.scope import Permission
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.finops.chargeback import Mode, body_digest, render_csv, render_json
from neurosphere_core.ledger import LedgerStore
from neurosphere_core.scope import IdentityScope

from neurosphere_api.authz import domain_from_path
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.finops.chargeback import service
from neurosphere_api.finops.chargeback.dependencies import get_max_entries, get_optional_aggregates
from neurosphere_api.finops.chargeback.models import ChargebackResponse
from neurosphere_api.finops.dependencies import Clock, get_clock, get_ledger_store
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = ["OPERATION_EXPORT", "OPERATION_READ", "PREFIX", "build_router", "register"]

PREFIX: Final = "/api/v1/finops/chargeback"
OPERATION_READ: Final = "finops.chargeback_read"
OPERATION_EXPORT: Final = "finops.chargeback_export"

DomainPath = Annotated[str, Path(min_length=1, max_length=512)]
ReadAuditDep = Annotated[
    ReadAudit,
    Depends(audited_read(Permission.DATA_READ, OPERATION_READ, domain_from_path("domain"))),
]
# The export depends on audited_read for its permission and scope; its allowed record is the
# export record written by ``_audit_export`` (with the body hash), not ``ReadAudit.allowed``.
ExportAuditDep = Annotated[
    ReadAudit,
    Depends(audited_read(Permission.DATA_EXPORT, OPERATION_EXPORT, domain_from_path("domain"))),
]
Store = Annotated[LedgerStore, Depends(get_ledger_store)]
Aggregates = Annotated[AggregateReader | None, Depends(get_optional_aggregates)]
Now = Annotated[Clock, Depends(get_clock)]
MaxEntries = Annotated[int, Depends(get_max_entries)]
CurrencyParam = Annotated[str, Query(pattern="^[A-Z]{3}$")]
ModeParam = Annotated[Mode, Query()]
FromParam = Annotated[date | None, Query(alias="from")]
ToParam = Annotated[date | None, Query(alias="to")]
ExportFormat = Annotated[Literal["csv", "json"], Query()]


async def _audit_export(
    request: Request,
    scope: IdentityScope,
    domain: str,
    *,
    fmt: str,
    mode: str,
    currency: str,
    window: tuple[str, str],
    rows: int,
    digest: str,
) -> None:
    """One ``finops.chargeback_export`` record: ids and the body hash only. Fails closed."""
    repository = getattr(request.app.state, "audit_repository", None)
    if not isinstance(repository, AuditRepository):
        raise DependencyTransientError(
            "the audit store is not configured", reason="audit_unavailable"
        )
    try:
        ctx = AuditContext.from_scope(
            scope,
            correlation_id="corr-" + correlation_id_of(request.scope).replace("-", ""),
            operation=OPERATION_EXPORT,
            channel="rest",
        )
        subject = make_subject(
            domain,
            "domain",
            state={
                "export_sha256": digest,
                "format": fmt,
                "mode": mode,
                "currency": currency,
                "window_start": window[0],
                "window_end": window[1],
                "row_count": rows,
            },
        )
        await repository.append(
            domain_audit_chain_id(scope.customer_id, domain), build_allowed(ctx, subject)
        )
    except Exception:
        raise DependencyTransientError(
            "the export could not be audited", reason="audit_unavailable"
        ) from None


def build_router() -> APIRouter:
    router = APIRouter(tags=["finops-chargeback"])

    @router.get("/domains/{domain}/cost-centers", response_model=ChargebackResponse)
    async def cost_centers(
        domain: DomainPath,
        audit: ReadAuditDep,
        store: Store,
        aggregates: Aggregates,
        clock: Now,
        max_entries: MaxEntries,
        from_: FromParam = None,
        to: ToParam = None,
        currency: CurrencyParam = "USD",
        mode: ModeParam = "showback",
    ) -> ChargebackResponse:
        now = clock()
        window = service.resolve_window(from_, to, now.date())
        response = await service.load_response(
            store,
            aggregates,
            customer_id=audit.scope.customer_id,  # derived scope only; never a request value
            domain_id=domain,
            mode=mode,
            currency=currency,
            window=window,
            now=now,
            max_entries=max_entries,
        )
        await audit.allowed([domain], len(response.rows))
        return response

    @router.get("/domains/{domain}/cost-centers/export")
    async def export_cost_centers(
        request: Request,
        domain: DomainPath,
        export: ExportAuditDep,
        store: Store,
        clock: Now,
        max_entries: MaxEntries,
        from_: FromParam = None,
        to: ToParam = None,
        currency: CurrencyParam = "USD",
        mode: ModeParam = "showback",
        format: ExportFormat = "csv",
    ) -> Response:
        now = clock()
        window = service.resolve_window(from_, to, now.date())
        report = await service.load_report(
            store,
            customer_id=export.scope.customer_id,
            domain_id=domain,
            mode=mode,
            currency=currency,
            window=window,
            today=now.date(),
            max_entries=max_entries,
        )
        if format == "csv":
            body, media = render_csv(report, now), "text/csv; charset=utf-8"
        else:
            body, media = render_json(report, now), "application/json"
        digest = body_digest(body)
        await _audit_export(
            request,
            export.scope,
            domain,
            fmt=format,
            mode=mode,
            currency=currency,
            window=(window.start.isoformat(), window.end.isoformat()),
            rows=len(report.rows),
            digest=digest,
        )
        return Response(
            content=body,
            media_type=media,
            headers={
                "Content-Disposition": f'attachment; filename="cost-centers-{mode}.{format}"',
                "X-Content-SHA256": digest,
                "Cache-Control": "no-store",
            },
        )

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
