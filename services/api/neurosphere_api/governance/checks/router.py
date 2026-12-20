"""CI/CD registration check route, ``POST /api/v1/governance/checks/registration`` (PRP-129).

Order, each step before the next reads anything:

1. Plane off (``NS_GOV_CHECK_ENABLED=false`` or not built) -> 404 ``not_found``.
2. ``require(registration.check)``: no role, a role without it, another cloud, an expired
   assignment -> 403 with a denial record (``require``'s recorder).
3. Per-principal rate limit -> 429 ``rate_limited`` with ``Retry-After`` and a denied audit
   record, before the body is read and before any store read.
4. Media type, then the 4096-byte body cap (declared length and streamed) -> 422
   ``unsupported_media_type`` / 413 ``body_too_large``; parse -> 422
   ``invalid_registration_check_request`` (unknown properties included), never echoing input.
5. :meth:`RegistrationChecker.evaluate` with the derived scope; one ``governance.
   registration_check`` audit record (ids and reason codes only); ``Cache-Control: no-store``.

The route only reads and writes that one audit record. It never calls the action executor, the
catalog service, a platform-control handler or HITL, and stores no check result.

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

import hashlib
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, Request, Response
from neurosphere_contracts.policy.v1.registration_check_request import RegistrationCheckRequest
from neurosphere_contracts.policy.v1.registration_check_response import RegistrationCheckResponse
from neurosphere_core.audit import (
    AuditContext,
    AuditRepository,
    build_after,
    build_denied,
    domain_audit_chain_id,
    make_subject,
)
from neurosphere_core.audit.content_guard import GUID
from neurosphere_core.auth.scope import Permission
from neurosphere_core.errors import (
    InvalidSchemaError,
    PayloadTooLargeError,
    RateLimitedError,
)
from neurosphere_core.governance.checks import CheckReport
from neurosphere_core.scope import IdentityScope
from pydantic import ValidationError

from neurosphere_api.authz import require
from neurosphere_api.authz.read_audit import read_audit_chain_id
from neurosphere_api.governance.checks.plane import GovCheckPlane, get_plane
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = [
    "MAX_BODY_BYTES",
    "OPERATION",
    "PATH",
    "PREFIX",
    "build_router",
    "register",
]

PREFIX: Final = "/api/v1/governance/checks"
PATH: Final = PREFIX + "/registration"
OPERATION: Final = "governance.registration_check"
MAX_BODY_BYTES: Final = 4096
_JSON: Final = "application/json"
_INVALID: Final = "invalid_registration_check_request"
_SAFE_REF: Final = re.compile(r"^[a-z0-9._-]{1,40}$")
_CORRELATION: Final = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_AUDIT_ATTRIBUTE: Final = "audit_repository"

_log = logging.getLogger("neurosphere_api.governance.checks")

CheckScope = Annotated[IdentityScope, Depends(require(Permission.REGISTRATION_CHECK))]
Plane = Annotated[GovCheckPlane, Depends(get_plane)]


def _correlation(request: Request) -> str:
    candidate = "corr-" + correlation_id_of(request.scope).replace("-", "")
    return candidate if _CORRELATION.fullmatch(candidate) else f"corr-{uuid.uuid4().hex}"


def _safe_ref(run_ref: str) -> str:
    """The run ref when it is short, lowercase and holds no GUID; else a 16-hex digest."""
    if _SAFE_REF.fullmatch(run_ref) and not GUID.search(run_ref):
        return run_ref
    return "h-" + hashlib.sha256(run_ref.encode("utf-8")).hexdigest()[:16]


def _too_large() -> PayloadTooLargeError:
    return PayloadTooLargeError("The body is larger than 4096 bytes.", reason="body_too_large")


async def _read_capped(stream: AsyncIterator[bytes]) -> bytes:
    data = bytearray()
    async for chunk in stream:
        data.extend(chunk)
        if len(data) > MAX_BODY_BYTES:
            raise _too_large()
    return bytes(data)


def _declared_length(value: str | None) -> None:
    if value is None:
        return
    try:
        declared = int(value)
    except ValueError:
        raise InvalidSchemaError("Invalid Content-Length.", reason=_INVALID) from None
    if declared > MAX_BODY_BYTES:
        raise _too_large()


def parse_request(raw: bytes) -> RegistrationCheckRequest:
    """The body as a ``RegistrationCheckRequest`` naming an agent or a version; 422 naming
    nothing from the input otherwise."""
    try:
        document = json.loads(raw)
        parsed = RegistrationCheckRequest.model_validate(document)
    except (ValueError, RecursionError, ValidationError):
        raise InvalidSchemaError(
            "The body is not a RegistrationCheckRequest.", reason=_INVALID
        ) from None
    body = parsed.root
    # The generator drops the schema's anyOf-required rule (PRP-110): at least one must be set.
    if getattr(body.agent_id, "root", None) is None and (
        getattr(body.agent_version_id, "root", None) is None
    ):
        raise InvalidSchemaError("Name agent_id or agent_version_id.", reason=_INVALID)
    return parsed


def _audit_repository(request: Request) -> AuditRepository | None:
    repository = getattr(request.app.state, _AUDIT_ATTRIBUTE, None)
    return repository if isinstance(repository, AuditRepository) else None


def _service_target(scope: IdentityScope) -> str:
    return f"{scope.cloud}:{scope.customer_id}:neurosphere:service:registration-check"


async def _record(
    request: Request,
    plane: GovCheckPlane,
    scope: IdentityScope,
    body: RegistrationCheckRequest,
    report: CheckReport,
) -> None:
    """One ``allow`` record per call: check id, run ref, result, codes. Never blocks."""
    repository = _audit_repository(request)
    if repository is None:
        plane.count("audit_store_unconfigured")
        _log.warning("registration check audit skipped: audit_store_unconfigured")
        return
    inner = body.root
    response = report.response
    state: dict[str, Any] = {
        "check_id": response.check_id.root,
        "run_ref": inner.pipeline.run_ref,
        "provider": inner.pipeline.provider,
        "environment": inner.environment.root,
        "result": response.result,
        "exit_code": response.exit_code,
        "checks": [[c.check, c.status, c.reason_code.root] for c in response.checks],
    }
    if report.subject_id is not None and report.domain_id is not None:
        entity_type = report.subject_id.split(":")[3]
        subject = make_subject(report.subject_id, entity_type, state=state)
        try:
            chain = domain_audit_chain_id(scope.customer_id, report.domain_id)
        except InvalidSchemaError:
            chain = read_audit_chain_id(scope.customer_id)
    else:
        subject = make_subject(_service_target(scope), "service", state=state)
        chain = read_audit_chain_id(scope.customer_id)
    detail = (
        f"check={response.check_id.root}:result={response.result}"
        f":exit={response.exit_code}:ref={_safe_ref(inner.pipeline.run_ref)}"
    )
    ctx = AuditContext.from_scope(
        scope, correlation_id=_correlation(request), operation=OPERATION, channel="rest"
    )
    try:
        await repository.append(
            chain, build_after(ctx, subject, result="succeeded", verified=False, detail=detail)
        )
    except Exception as exc:  # a read is not a mutation: log and count (PRP-48 decision 3)
        plane.count("audit_write_failed")
        _log.warning("registration check audit failed: %s", type(exc).__name__)


async def _record_rate_limited(
    request: Request, plane: GovCheckPlane, scope: IdentityScope
) -> None:
    repository = _audit_repository(request)
    if repository is None:
        return
    ctx = AuditContext.from_scope(
        scope, correlation_id=_correlation(request), operation=OPERATION, channel="rest"
    )
    try:
        await repository.append(
            read_audit_chain_id(scope.customer_id),
            build_denied(ctx, code="rate_limited", reason="rate_limited"),
        )
    except Exception as exc:
        plane.count("audit_write_failed")
        _log.warning("registration check denial audit failed: %s", type(exc).__name__)


def build_router() -> APIRouter:
    router = APIRouter(tags=["governance-checks"])

    # The body is not a declared request model: FastAPI's own 422 would echo the input, and the
    # rate limit must run before the body is read.
    @router.post("/registration", response_model=RegistrationCheckResponse)
    async def registration_check(
        request: Request, response: Response, plane: Plane, scope: CheckScope
    ) -> RegistrationCheckResponse:
        """Ask whether an agent version is registered, approved, free of open policy
        violations, risk-assessed and safety-evaluated. Body: a `RegistrationCheckRequest`
        (at most 4096 bytes). The answer reports recorded state at `decided_at`: a pass is
        not an approval, and the check blocks nothing by itself (the pipeline decides).
        Needs `registration.check`."""
        response.headers["Cache-Control"] = "no-store"
        try:
            plane.limiter.acquire(scope)
        except RateLimitedError:
            plane.count("rate_limited")
            await _record_rate_limited(request, plane, scope)
            raise
        media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media != _JSON:
            raise InvalidSchemaError("Unsupported media type.", reason="unsupported_media_type")
        _declared_length(request.headers.get("content-length"))
        body = parse_request(await _read_capped(request.stream()))
        report = await plane.checker.evaluate(scope, body, now=plane.clock())
        await _record(request, plane, scope, body, report)
        return report.response

    return router


def register(registry: RouterRegistry) -> None:
    """Router-registry hook (see ``neurosphere_api/routers.py``). No ``/v1`` alias."""
    registry.register(PREFIX, build_router())
