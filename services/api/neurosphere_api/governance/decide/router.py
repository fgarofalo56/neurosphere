"""Decision API routes, mounted at ``/api/v1/governance/decide`` (PRP-114 item 2).

| Method | Path       | Who                                                                 |
|--------|------------|---------------------------------------------------------------------|
| POST   | ``""``     | a registered producer (``Authorization: Bearer <producer>.<secret>``) |
| GET    | ``/status``| ``govpolicy.read`` on the customer-control domain                     |

``POST`` is in the authz producer category (``PRODUCER_AUTHENTICATED_PATHS``, exact path, POST
only). Order: ingest not configured -> 503 ``ingest_not_configured``; credential -> 401 (the
ingest body), other cloud -> 403 ``cloud_mismatch``; component off -> 503
``capability_unavailable`` (the guard treats it as unavailable); media type, body cap and parse
-> 422 ``unsupported_media_type`` / ``body_too_large`` / ``invalid_decision_request``
(as ingest; never echoing the body); then :meth:`DecideService.decide`. The answer
carries ``X-NS-Guard-Failure-Mode``. There is no ``/v1/governance`` alias.

The service lives on ``app.state.governance_decide`` (``runtime/builders/governance_decide.py``).

No ``from __future__ import annotations``: FastAPI inspects these signatures.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from neurosphere_contracts.policy.v1.policy_decision_response import PolicyDecisionResponse
from neurosphere_core.auth.scope import Permission
from neurosphere_core.auth.scope.permissions import customer_control_domain_id
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError
from neurosphere_core.scope import IdentityScope

from neurosphere_api.authz.dependencies import AuthzTarget
from neurosphere_api.authz.read_audit import ReadAudit, audited_read
from neurosphere_api.governance.decide.alerts import parse_fail_open_header
from neurosphere_api.governance.decide.models import (
    FAIL_OPEN_HEADER,
    FAILURE_MODE_HEADER,
    MAX_BODY_BYTES,
    DecideStatusView,
)
from neurosphere_api.governance.decide.service import DecideService, parse_request
from neurosphere_api.ingest.limits import check_declared_length, read_limited
from neurosphere_api.ingest.reasons import ReasonCode
from neurosphere_api.ingest.service import IngestService
from neurosphere_api.middleware import correlation_id_of
from neurosphere_api.routers import RouterRegistry

__all__ = ["PREFIX", "STATE_ATTRIBUTE", "build_router", "configure_decide", "register"]

PREFIX: Final = "/api/v1/governance/decide"
STATE_ATTRIBUTE: Final = "governance_decide"
CAPABILITY_UNAVAILABLE: Final = "capability_unavailable"
_JSON: Final = "application/json"


def configure_decide(app: FastAPI, service: DecideService | None) -> None:
    setattr(app.state, STATE_ATTRIBUTE, service)


def _ingest(request: Request) -> IngestService:
    service = getattr(request.app.state, "ingest_service", None)
    if not isinstance(service, IngestService):
        raise DependencyTransientError("Ingest is not configured.", reason="ingest_not_configured")
    return service


def _decide(request: Request) -> DecideService:
    service = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if not isinstance(service, DecideService):
        raise DependencyTransientError(
            "the decision service is not enabled in this deployment",
            reason=CAPABILITY_UNAVAILABLE,
        )
    return service


def _control_domain(request: Request, scope: IdentityScope) -> AuthzTarget:
    return AuthzTarget(domain_id=customer_control_domain_id(scope.cloud, scope.customer_id))


def _correlation(request: Request) -> str:
    return "corr-" + correlation_id_of(request.scope).replace("-", "")


StatusRead = Annotated[
    ReadAudit,
    Depends(audited_read(Permission.GOVPOLICY_READ, "govpolicy.decide_status", _control_domain)),
]


def build_router() -> APIRouter:
    router = APIRouter(tags=["governance-decide"])

    # The body is not a declared request model: FastAPI's own 422 would echo the input, and
    # the credential must be checked before the body is read.
    @router.post("", response_model=PolicyDecisionResponse)
    async def decide(request: Request, response: Response) -> PolicyDecisionResponse:
        """Ask whether a model call, tool use or data access matches a published policy at the
        `sdk` point. Body: a `PolicyDecisionRequest` naming one of the producer's agents.

        Advisory: the SDK guard is cooperative, not a security boundary.
        """
        producer = _ingest(request).authenticate_producer(request.headers.get("authorization"))
        service = _decide(request)
        media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media != _JSON:
            raise InvalidSchemaError(
                "Unsupported media type.", reason=ReasonCode.UNSUPPORTED_MEDIA_TYPE
            )
        check_declared_length(request.headers.get("content-length"), MAX_BODY_BYTES)
        raw = await read_limited(request.stream(), MAX_BODY_BYTES)
        body = parse_request(raw)
        answer = await service.decide(
            producer,
            body,
            correlation_id=_correlation(request),
            fail_open_report=parse_fail_open_header(request.headers.get(FAIL_OPEN_HEADER)),
        )
        response.headers[FAILURE_MODE_HEADER] = service.failure_mode()
        return answer

    @router.get("/status", response_model=DecideStatusView)
    async def decide_status(request: Request, audit: StatusRead) -> DecideStatusView:
        """Per-producer decision counters of the caller's customer (this API replica)."""
        view = _decide(request).status(audit.scope)
        await audit.allowed(
            [customer_control_domain_id(audit.scope.cloud, audit.scope.customer_id)],
            len(view.producers),
        )
        return view

    return router


def register(registry: RouterRegistry) -> None:
    """Router-registry hook (see ``neurosphere_api/routers.py``). No ``/v1`` alias."""
    registry.register(PREFIX, build_router())
