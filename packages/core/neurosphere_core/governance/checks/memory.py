"""In-memory fakes of the registration check ports, for tests and local composition.

They apply the same scope rule as the real adapters: an entity is returned only when it is in a
domain the scope can read (``data.read``) in the scope's own cloud and customer.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion

from neurosphere_core.auth.scope.permissions import Permission, domains_with_permission
from neurosphere_core.governance.checks.ports import (
    ApprovalRequirement,
    PlaneUnavailableError,
    RiskSystem,
    VersionList,
    ViolationList,
)
from neurosphere_core.scope import IdentityScope

__all__ = [
    "InMemoryApprovalReader",
    "InMemoryCatalogReader",
    "InMemoryRiskReader",
    "InMemorySafetyReader",
    "InMemoryViolationReader",
    "UnavailableReader",
]


def _readable(scope: IdentityScope, domain_id: str) -> bool:
    now = datetime.now(UTC)
    return domain_id in domains_with_permission(scope, Permission.DATA_READ, now=now)


@dataclass
class InMemoryCatalogReader:
    entities: dict[str, Agent | AgentVersion] = field(default_factory=dict)
    truncate_versions: bool = False
    calls: list[str] = field(default_factory=list)

    def add(self, *entities: Agent | AgentVersion) -> None:
        for entity in entities:
            self.entities[entity.id] = entity

    async def get(self, scope: IdentityScope, entity_id: str) -> Agent | AgentVersion | None:
        self.calls.append("get")
        entity = self.entities.get(entity_id)
        if entity is None or not _readable(scope, entity.domain_id.root):
            return None
        return entity

    async def versions_of(self, scope: IdentityScope, agent_id: str, domain_id: str) -> VersionList:
        self.calls.append("versions_of")
        items = tuple(
            e
            for e in self.entities.values()
            if isinstance(e, AgentVersion)
            and e.agent_id == agent_id
            and e.domain_id.root == domain_id
            and _readable(scope, domain_id)
        )
        return VersionList(items, self.truncate_versions)


@dataclass
class InMemoryApprovalReader:
    requirement: ApprovalRequirement = "not_required"

    async def approval_requirement(
        self, scope: IdentityScope, version: AgentVersion, *, now: datetime
    ) -> ApprovalRequirement:
        return self.requirement


@dataclass
class InMemoryViolationReader:
    """``by_subject`` maps a subject id to the severities of its open violations."""

    by_subject: dict[str, list[str]] = field(default_factory=dict)
    truncated: bool = False

    async def open_violations(
        self, scope: IdentityScope, domain_id: str, subject_ids: tuple[str, ...]
    ) -> ViolationList:
        found = [s for sid in subject_ids for s in self.by_subject.get(sid, [])]
        return ViolationList(tuple(found), self.truncated)


@dataclass
class InMemoryRiskReader:
    systems: list[tuple[RiskSystem, tuple[str, ...]]] = field(default_factory=list)
    tiers: dict[str, str] = field(default_factory=dict)
    approved: set[str] = field(default_factory=set)

    def add(
        self,
        system: RiskSystem,
        members: Iterable[str],
        *,
        tier: str | None = None,
        approved: bool = False,
    ) -> None:
        self.systems.append((system, tuple(members)))
        if tier is not None:
            self.tiers[system.ai_system_id] = tier
        if approved:
            self.approved.add(system.ai_system_id)

    async def systems_containing(
        self, scope: IdentityScope, member_ids: tuple[str, ...]
    ) -> tuple[RiskSystem, ...]:
        return tuple(s for s, members in self.systems if any(m in members for m in member_ids))

    async def latest_tier(
        self, scope: IdentityScope, domain_id: str, ai_system_id: str
    ) -> str | None:
        return self.tiers.get(ai_system_id)

    async def assessment_approved(
        self, scope: IdentityScope, domain_id: str, ai_system_id: str
    ) -> bool:
        return ai_system_id in self.approved


@dataclass
class InMemorySafetyReader:
    evaluated_ids: set[str] = field(default_factory=set)

    async def evaluated(self, scope: IdentityScope, version: AgentVersion) -> bool:
        return version.id in self.evaluated_ids


class UnavailableReader:
    """Every port method raises :class:`PlaneUnavailableError` (an absent plane)."""

    def __getattr__(self, name: str) -> object:
        async def unavailable(*args: object, **kwargs: object) -> object:
            raise PlaneUnavailableError(name)

        return unavailable
