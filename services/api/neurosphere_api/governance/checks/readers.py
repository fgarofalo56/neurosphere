"""Adapters from the installed planes to the registration check ports (PRP-129 item 4).

Each adapter reads ``app.state`` at call time, so a plane that is off, not built or built later
reports ``unknown`` with its ``*_unavailable`` reason (via :class:`PlaneUnavailableError`) and
never ``pass``. They read only; none calls the action executor, ``CatalogService``, a
platform-control handler or HITL.

* :class:`CatalogRepositoryReader` - ``CatalogRepository.get_entity`` (scope-filtered) and a
  bounded scan of one domain's agent versions.
* :class:`PolicyApprovalReader` - PRP-108's ``RegistrationCheck`` over the PRP-105 decider
  (``app.state.governance_policy`` and ``app.state.catalog_registration_factory``).
* :class:`PolicyViolationReader` - open violations from the PRP-105 ``ViolationStore``.
* :class:`RiskRegisterAdapter` - PRP-127's ``RiskRegisterReader`` (``app.state.risk_register``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Final

from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_core.catalog import CatalogRepository, EntityFilter
from neurosphere_core.governance.checks import (
    ApprovalRequirement,
    PlaneUnavailableError,
    RiskSystem,
    VersionList,
    ViolationList,
)
from neurosphere_core.governance.policy import ViolationFilters
from neurosphere_core.paging import PageRequest
from neurosphere_core.scope import IdentityScope

__all__ = [
    "CatalogRepositoryReader",
    "PolicyApprovalReader",
    "PolicyViolationReader",
    "RiskRegisterAdapter",
]

#: Bounded scans: pages of 200, at most this many pages, then ``truncated``.
_PAGE: Final = 200
_MAX_PAGES: Final = 5
_POLICY_STATE: Final = "governance_policy"
_REGISTRATION_FACTORY: Final = "catalog_registration_factory"
_RISK_STATE: Final = "risk_register"


class CatalogRepositoryReader:
    def __init__(self, repository: CatalogRepository) -> None:
        self._repository = repository

    async def get(self, scope: IdentityScope, entity_id: str) -> Agent | AgentVersion | None:
        entity = await self._repository.get_entity(scope, entity_id)
        return entity if isinstance(entity, Agent | AgentVersion) else None

    async def versions_of(self, scope: IdentityScope, agent_id: str, domain_id: str) -> VersionList:
        found: list[AgentVersion] = []
        cursor: str | None = None
        for _ in range(_MAX_PAGES):
            page = await self._repository.list_entities(
                scope,
                EntityFilter(entity_types=["agent_version"], domain_ids=[domain_id]),
                PageRequest(page_size=_PAGE, cursor=cursor),
            )
            found.extend(
                e for e in page.items if isinstance(e, AgentVersion) and e.agent_id == agent_id
            )
            cursor = page.next_cursor
            if cursor is None:
                return VersionList(tuple(found))
        return VersionList(tuple(found), truncated=True)


def _state(app: Any, name: str) -> Any:
    value = getattr(app.state, name, None)
    if value is None:
        raise PlaneUnavailableError(name)
    return value


class PolicyApprovalReader:
    """Whether a published ``required_approval`` rule applies to the version (PRP-108)."""

    def __init__(self, app: Any) -> None:
        self._app = app

    async def approval_requirement(
        self, scope: IdentityScope, version: AgentVersion, *, now: datetime
    ) -> ApprovalRequirement:
        plane = _state(self._app, _POLICY_STATE)
        factory = _state(self._app, _REGISTRATION_FACTORY)
        decider = getattr(plane, "decider", None)
        if decider is None or not callable(factory):
            raise PlaneUnavailableError("registration")
        runner: Any = factory(decider)
        result = await runner.run(scope, version, now=now)
        statuses = {r.check_id: r.status for r in result.results}
        if statuses.get("registration_snapshot") == "unknown":
            return "unknown"
        # ``failed`` is an enforced (deny) approval rule; ``warning`` is audit mode, which
        # observes and never requires (PRP-108: audit findings are warnings, not failures).
        if statuses.get("registration_required_approval") == "failed":
            return "required"
        return "not_required"


class PolicyViolationReader:
    """Severities of OPEN violations (``excepted`` is not open) on the subjects in one domain."""

    def __init__(self, app: Any) -> None:
        self._app = app

    async def open_violations(
        self, scope: IdentityScope, domain_id: str, subject_ids: tuple[str, ...]
    ) -> ViolationList:
        plane = _state(self._app, _POLICY_STATE)
        store = getattr(plane, "violations", None)
        if store is None:
            raise PlaneUnavailableError("violations")
        severities: list[str] = []
        truncated = False
        for subject in dict.fromkeys(subject_ids):
            cursor: str | None = None
            for _ in range(_MAX_PAGES):
                page = await store.list(
                    scope.customer_id,
                    ViolationFilters(domain_ids=(domain_id,), status="open", subject_id=subject),
                    PageRequest(page_size=_PAGE, cursor=cursor),
                )
                severities.extend(
                    str(getattr(s.violation.severity, "root", s.violation.severity))
                    for s in page.items
                    if s.violation.status == "open"
                )
                cursor = page.next_cursor
                if cursor is None:
                    break
            else:
                truncated = True
        return ViolationList(tuple(severities), truncated)


class RiskRegisterAdapter:
    """Ids, state, the tier token and the assessment status only: never a name or a narrative."""

    def __init__(self, app: Any) -> None:
        self._app = app

    def _reader(self) -> Any:
        plane = _state(self._app, _RISK_STATE)
        reader = getattr(plane, "reader", None)
        if reader is None:
            raise PlaneUnavailableError("risk")
        return reader

    async def systems_containing(
        self, scope: IdentityScope, member_ids: tuple[str, ...]
    ) -> tuple[RiskSystem, ...]:
        reader = self._reader()
        seen: dict[tuple[str, str], RiskSystem] = {}
        for member in dict.fromkeys(member_ids):
            for system in await reader.systems_containing(member, scope):
                key = (system.domain_id.root, system.ai_system_id.root)
                seen[key] = RiskSystem(key[1], key[0], system.state)
        return tuple(seen.values())

    async def latest_tier(
        self, scope: IdentityScope, domain_id: str, ai_system_id: str
    ) -> str | None:
        determination = await self._reader().latest_determination(scope, domain_id, ai_system_id)
        return None if determination is None else str(determination.tier)

    async def assessment_approved(
        self, scope: IdentityScope, domain_id: str, ai_system_id: str
    ) -> bool:
        assessment = await self._reader().latest_assessment(scope, domain_id, ai_system_id)
        return assessment is not None and assessment.status == "approved"
