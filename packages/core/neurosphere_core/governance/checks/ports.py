"""Read-only ports of the registration check (PRP-129).

Each port reads one plane on behalf of the caller's server-derived scope. None of them writes,
and none takes a cloud, customer or domain from the request: the engine passes the domain of an
entity it already found inside the caller's permitted domains. An adapter that cannot reach its
plane raises :class:`PlaneUnavailableError`; the engine reports that check ``unknown`` with the
check's ``*_unavailable`` reason, never ``pass``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion

from neurosphere_core.scope import IdentityScope

__all__ = [
    "ApprovalReader",
    "ApprovalRequirement",
    "CatalogReader",
    "PlaneUnavailableError",
    "RiskReader",
    "RiskSystem",
    "SafetyReader",
    "VersionList",
    "ViolationList",
    "ViolationReader",
]

ApprovalRequirement = Literal["required", "not_required", "unknown"]


class PlaneUnavailableError(Exception):
    """The plane a port reads is not installed or not reachable (reason logged, never shown)."""


@dataclass(frozen=True, slots=True)
class VersionList:
    """Agent versions of one agent in one domain; ``truncated`` when the bounded scan stopped."""

    items: tuple[AgentVersion, ...]
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class ViolationList:
    """Severities of the OPEN violations on a subject (excepted ones are not open)."""

    severities: tuple[str, ...]
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class RiskSystem:
    """An AI system that lists the subject as a member: ids and state only, never a name."""

    ai_system_id: str
    domain_id: str
    state: str


@runtime_checkable
class CatalogReader(Protocol):
    async def get(self, scope: IdentityScope, entity_id: str) -> Agent | AgentVersion | None:
        """The agent or agent version, or ``None`` when missing, of another type or out of
        ``scope`` (indistinguishable)."""
        ...

    async def versions_of(
        self, scope: IdentityScope, agent_id: str, domain_id: str
    ) -> VersionList: ...


@runtime_checkable
class ApprovalReader(Protocol):
    async def approval_requirement(
        self, scope: IdentityScope, version: AgentVersion, *, now: datetime
    ) -> ApprovalRequirement:
        """Whether a published registration rule requires approval of ``version`` (PRP-108)."""
        ...


@runtime_checkable
class ViolationReader(Protocol):
    async def open_violations(
        self, scope: IdentityScope, domain_id: str, subject_ids: tuple[str, ...]
    ) -> ViolationList: ...


@runtime_checkable
class RiskReader(Protocol):
    async def systems_containing(
        self, scope: IdentityScope, member_ids: tuple[str, ...]
    ) -> tuple[RiskSystem, ...]: ...

    async def latest_tier(
        self, scope: IdentityScope, domain_id: str, ai_system_id: str
    ) -> str | None:
        """The recorded tier token of the current determination, ``None`` when none."""
        ...

    async def assessment_approved(
        self, scope: IdentityScope, domain_id: str, ai_system_id: str
    ) -> bool: ...


@runtime_checkable
class SafetyReader(Protocol):
    """PRP-131 (W32) supplies this; until then the engine has none and reports ``unknown``."""

    async def evaluated(self, scope: IdentityScope, version: AgentVersion) -> bool: ...
