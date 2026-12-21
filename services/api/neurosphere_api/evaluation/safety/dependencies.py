"""``app.state.safety_evaluations``: the installed safety-record service (PRP-131).

Installed by ``runtime/builders/cards.py``. ``None`` plus an off reason means the component is
disabled: reads answer 200 ``available: false`` and writes answer 503
``safety_records_unconfigured``. The subject lookup reads the catalog WITH THE CALLER'S SCOPE.
"""

from typing import Any, Final

from fastapi import FastAPI, Request
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError
from neurosphere_core.evaluation.safety import SafetyRecordService, SubjectInfo
from neurosphere_core.scope import IdentityScope

__all__ = [
    "OFF_REASON_ATTRIBUTE",
    "STATE_ATTRIBUTE",
    "catalog_subject_lookup",
    "configure_safety_records",
    "installed_service",
    "off_reason",
    "require_service",
]

STATE_ATTRIBUTE: Final = "safety_evaluations"
OFF_REASON_ATTRIBUTE: Final = "safety_evaluations_off_reason"
UNCONFIGURED: Final = "safety_records_unconfigured"


def configure_safety_records(
    app: FastAPI, service: SafetyRecordService | None, reason: str | None
) -> None:
    setattr(app.state, STATE_ATTRIBUTE, service)
    setattr(app.state, OFF_REASON_ATTRIBUTE, reason)


def installed_service(request: Request) -> SafetyRecordService | None:
    found = getattr(request.app.state, STATE_ATTRIBUTE, None)
    return found if isinstance(found, SafetyRecordService) else None


def off_reason(request: Request) -> str:
    reason = getattr(request.app.state, OFF_REASON_ATTRIBUTE, None)
    return reason if isinstance(reason, str) and reason else UNCONFIGURED


def require_service(request: Request) -> SafetyRecordService:
    service = installed_service(request)
    if service is None:
        raise DependencyTransientError("safety records are not configured", reason=UNCONFIGURED)
    return service


def catalog_subject_lookup(repository: Any):
    """Subject lookup over a ``CatalogRepository``, always with the caller's own scope."""

    async def lookup(scope: IdentityScope, entity_id: str) -> SubjectInfo | None:
        try:
            entity = await repository.get_entity(scope, entity_id)
        except InvalidSchemaError:
            return None  # a malformed id is answered like an unknown one
        if entity is None:
            return None
        body = entity.model_dump(mode="json")
        kind = body.get("entity_type")
        domain = body.get("id") if kind == "domain" else body.get("domain_id")
        if not isinstance(kind, str) or not isinstance(domain, str):
            return None
        return SubjectInfo(entity_type=kind, domain_id=domain)

    return lookup
