"""Agent and model card routes (PRP-131 item 4), mounted at ``/api/v1/cards``.

| Method | Path                                                              | Permission    |
|--------|-------------------------------------------------------------------|---------------|
| GET    | ``/domains/{domain}/agent-versions/{id}``                         | ``data.read`` |
| GET    | ``/domains/{domain}/model-deployments/{id}``                      | ``data.read`` |
| GET    | ``/domains/{domain}/exports/agent-versions/{id}?format=``         | ``data.export`` |
| GET    | ``/domains/{domain}/exports/model-deployments/{id}?format=``      | ``data.export`` |

``{id}`` may be an agent id on the agent route: it resolves to the agent's current version and the
card says so. Export (``format=json`` default, or ``markdown``) is its own route because it needs
a different permission, and the permission of a route is declared statically. The permission is
checked before the subject is read: a caller without it gets 403 whatever the id is. A subject that
is missing, outside the scope, in another domain or of the wrong kind is one 404. Every export
writes one ``card.export`` audit record (ids and the card hash only) BEFORE the body is returned
and fails closed when the audit store cannot take it.

A card is generated on demand and nothing is stored. It lists recorded facts and states no
verdict.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

import re
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from neurosphere_core.audit import (
    AuditContext,
    AuditRepository,
    build_allowed,
    build_denied,
    domain_audit_chain_id,
    make_subject,
)
from neurosphere_core.auth.scope import Permission
from neurosphere_core.cards import BuiltCard, CardBuilder, render_markdown
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError, NotFoundError
from neurosphere_core.scope import IdentityScope

from neurosphere_api.authz import domain_from_path
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.cards.dependencies import require_builder
from neurosphere_api.cards.models import CardView, card_view
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = ["PREFIX", "build_router", "register"]

PREFIX: Final = "/api/v1/cards"
CARD_NOT_FOUND: Final = "card_subject_not_found"
OPERATION_EXPORT: Final = "card.export"

DomainPath = Annotated[str, Path(min_length=1, max_length=512)]
SubjectPath = Annotated[str, Path(min_length=1, max_length=512)]
ReadAuditDep = Annotated[
    ReadAudit,
    Depends(audited_read(Permission.DATA_READ, "card.read", domain_from_path("domain"))),
]
# The export route depends on audited_read for its permission and scope; its allowed record is the
# card.export record written by _audit_export (with the card hash), not ReadAudit.allowed.
ExportAuditDep = Annotated[
    ReadAudit,
    Depends(audited_read(Permission.DATA_EXPORT, "card.export", domain_from_path("domain"))),
]
Builder = Annotated[CardBuilder, Depends(require_builder)]
ExportFormat = Annotated[Literal["json", "markdown"], Query()]


def _correlation(request: Request) -> str:
    return "corr-" + correlation_id_of(request.scope).replace("-", "")


def _audit_repository(request: Request) -> AuditRepository | None:
    found = getattr(request.app.state, "audit_repository", None)
    return found if isinstance(found, AuditRepository) else None


async def _resolve(
    request: Request,
    builder: CardBuilder,
    scope: IdentityScope,
    domain: str,
    subject_id: str,
    kind: str,
) -> BuiltCard:
    built = await builder.build_with_context(scope, domain, subject_id)
    if built is None or built.card.card_kind != kind:
        await _record_not_found(request, scope, domain, subject_id)
        raise NotFoundError("not found", reason=CARD_NOT_FOUND)
    return built


async def _record_not_found(
    request: Request, scope: IdentityScope, domain: str, subject_id: str
) -> None:
    repository = _audit_repository(request)
    if repository is None or not domain.startswith(f"{scope.cloud}:{scope.customer_id}:"):
        return
    try:
        ctx = AuditContext.from_scope(
            scope, correlation_id=_correlation(request), operation="card.read", channel="rest"
        )
        chain = domain_audit_chain_id(scope.customer_id, domain)
        subject = make_subject(subject_id, "agent_version") if _is_canonical(subject_id) else None
        await repository.append(
            chain, build_denied(ctx, code="not_found", reason=CARD_NOT_FOUND, subject=subject)
        )
    except (InvalidSchemaError, ValueError):
        return  # an id or domain no chain or subject can encode: the 404 still stands


_CANONICAL: Final = re.compile(
    r"^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._/=-]+$"
)


def _is_canonical(value: str) -> bool:
    return len(value) <= 512 and _CANONICAL.fullmatch(value) is not None


async def _audit_export(
    request: Request,
    scope: IdentityScope,
    domain: str,
    built: BuiltCard,
    fmt: str,
) -> None:
    """One ``card.export`` record: ids and the card hash only. Fails closed."""
    repository = _audit_repository(request)
    if repository is None:
        raise DependencyTransientError(
            "the audit store is not configured", reason="audit_unavailable"
        )
    card = built.card
    try:
        ctx = AuditContext.from_scope(
            scope,
            correlation_id=_correlation(request),
            operation=OPERATION_EXPORT,
            channel="rest",
        )
        subject = make_subject(
            card.subject_id,
            "model_deployment" if card.card_kind == "model_card" else "agent_version",
            state={
                "card_id": card.card_id.root,
                "export_sha256": card.export_sha256,
                "format": fmt,
                "template_version": built.template_version,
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
    router = APIRouter(tags=["cards"])

    @router.get("/domains/{domain}/agent-versions/{subject_id:path}", response_model=CardView)
    async def agent_card(
        request: Request,
        domain: DomainPath,
        subject_id: SubjectPath,
        audit: ReadAuditDep,
        builder: Builder,
    ) -> CardView:
        built = await _resolve(request, builder, audit.scope, domain, subject_id, "agent_card")
        await audit.allowed([domain], len(built.card.fields))
        return card_view(built)

    @router.get("/domains/{domain}/model-deployments/{subject_id:path}", response_model=CardView)
    async def model_card(
        request: Request,
        domain: DomainPath,
        subject_id: SubjectPath,
        audit: ReadAuditDep,
        builder: Builder,
    ) -> CardView:
        built = await _resolve(request, builder, audit.scope, domain, subject_id, "model_card")
        await audit.allowed([domain], len(built.card.fields))
        return card_view(built)

    async def _export(
        request: Request,
        scope: IdentityScope,
        builder: CardBuilder,
        domain: str,
        subject_id: str,
        kind: str,
        fmt: str,
    ) -> Response:
        built = await _resolve(request, builder, scope, domain, subject_id, kind)
        await _audit_export(request, scope, domain, built, fmt)
        stem = built.card.card_id.root
        if fmt == "markdown":
            text = render_markdown(
                built.card,
                template_version=built.template_version,
                safety_records=built.safety_records,
            )
            return Response(
                content=text,
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{stem}.md"'},
            )
        return Response(
            content=card_view(built).model_dump_json(),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{stem}.json"'},
        )

    @router.get("/domains/{domain}/exports/agent-versions/{subject_id:path}")
    async def export_agent_card(
        request: Request,
        domain: DomainPath,
        subject_id: SubjectPath,
        export: ExportAuditDep,
        builder: Builder,
        format: ExportFormat = "json",
    ) -> Response:
        return await _export(
            request, export.scope, builder, domain, subject_id, "agent_card", format
        )

    @router.get("/domains/{domain}/exports/model-deployments/{subject_id:path}")
    async def export_model_card(
        request: Request,
        domain: DomainPath,
        subject_id: SubjectPath,
        export: ExportAuditDep,
        builder: Builder,
        format: ExportFormat = "json",
    ) -> Response:
        return await _export(
            request, export.scope, builder, domain, subject_id, "model_card", format
        )

    return router


def register(registry: RouterRegistry) -> None:
    registry.register(PREFIX, build_router())
