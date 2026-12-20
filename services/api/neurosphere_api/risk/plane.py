"""The installed risk register: ``app.state.risk_register`` (set by ``runtime/builders/risk.py``).

The catalog member lookup lives here: it reads each member WITH THE CALLER'S SCOPE through the
catalog repository (``get_entity`` answers ``None`` for a missing entity and for one outside the
scope alike), so the register can never group an agent the caller cannot see.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from typing import Any, Final

from fastapi import FastAPI
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.risk import MemberInfo, MemberLookup, RiskRegisterReader, RiskRegisterService
from neurosphere_core.scope import IdentityScope

__all__ = [
    "OFF_REASON_ATTRIBUTE",
    "STATE_ATTRIBUTE",
    "RiskPlane",
    "catalog_member_lookup",
    "configure_risk_register",
    "library_control_ids",
]

STATE_ATTRIBUTE: Final = "risk_register"
OFF_REASON_ATTRIBUTE: Final = "risk_register_off_reason"


@dataclass(frozen=True, slots=True)
class RiskPlane:
    service: RiskRegisterService
    reader: RiskRegisterReader


def configure_risk_register(app: FastAPI, plane: RiskPlane | None, off_reason: str | None) -> None:
    setattr(app.state, STATE_ATTRIBUTE, plane)
    setattr(app.state, OFF_REASON_ATTRIBUTE, off_reason)


def catalog_member_lookup(repository: Any) -> MemberLookup:
    """Member lookup over a ``CatalogRepository``, always with the caller's own scope."""

    async def lookup(scope: IdentityScope, entity_id: str) -> MemberInfo | None:
        entity = await repository.get_entity(scope, entity_id)
        if entity is None:
            return None
        body = entity.model_dump(mode="json")
        domain = body.get("id") if body.get("entity_type") == "domain" else body.get("domain_id")
        kind = body.get("entity_type")
        if not isinstance(domain, str) or not isinstance(kind, str):
            return None
        return MemberInfo(entity_type=kind, domain_id=domain)

    return lookup


@functools.cache
def _control_ids() -> frozenset[str]:
    # Lazy: the compliance library is read only when an assessment names a control.
    from neurosphere_core.compliance import load_library

    return frozenset(load_library().control_ids())


def library_control_ids() -> frozenset[str]:
    """Control ids of the shipped control library (read only, cached per process)."""
    try:
        return _control_ids()
    except Exception:
        raise DependencyTransientError(
            "compliance library is unavailable", reason="compliance_library_unavailable"
        ) from None
