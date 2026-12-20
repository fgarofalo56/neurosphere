"""Catalog-backed subject facts for campaigns and attest checks (PRP-130 items 2 and 5).

Everything goes through the ``CatalogRepository`` with the scope the CALLER passes in: the API
passes the requesting person's scope (so it never sees a subject the person cannot see), the
worker passes its own derived scope (so it never selects outside the domains it was granted).
Reads are bounded by a :class:`RunBudget`; a cut-short owner read (page cap or deadline) leaves
the subject out and marks the result ``truncated`` rather than guessing its owners.

Owners are the targets of the subject's PRESENTED ``owned_by`` edges (an edge a steward
rejected is hidden and counts for nothing), resolved to the owner record in scope. The maker of
a subject is the person who recorded its first revision, when a revision store is wired; with no
store the maker is unknown and the maker rule cannot apply (documented in the runbook).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Protocol

from neurosphere_core.catalog.attestation.planner import OwnerFact, SubjectFact
from neurosphere_core.catalog.protocol import CatalogEntity, CatalogRepository
from neurosphere_core.catalog.revisions.store import RevisionStore
from neurosphere_core.governance.policy.rules.base import (
    RuleContext,
    RunBudget,
    strings_of,
    text_of,
)
from neurosphere_core.governance.policy.rules.scan import iter_entities, node_edges
from neurosphere_core.scope import IdentityScope

__all__ = ["CatalogSubjectDirectory", "DirectoryResult", "SubjectDirectory"]

_PERSON: Final = re.compile(
    r"^(commercial|government):[a-z0-9._-]{1,128}:entra:person:p-[0-9a-f]{64}$"
)
_SUBJECT_TYPE: Final = {"owner_recertification": "owner", "agent_attestation": "agent"}
_DEFAULT_SUBJECTS: Final = 2000
_DEFAULT_SECONDS: Final = 60.0


@dataclass(frozen=True, slots=True)
class DirectoryResult:
    facts: tuple[SubjectFact, ...]
    truncated: bool
    reason: str | None = None


class SubjectDirectory(Protocol):
    async def facts(
        self,
        scope: IdentityScope,
        domain_id: str,
        kind: str,
        now: datetime,
        *,
        max_subjects: int = ...,
        max_seconds: float = ...,
    ) -> DirectoryResult: ...

    async def fact(
        self, scope: IdentityScope, subject_id: str, now: datetime, *, with_maker: bool = False
    ) -> SubjectFact | None: ...


def _owner_fact(entity: CatalogEntity) -> OwnerFact:
    body: dict[str, Any] = entity.model_dump(mode="json")
    principal = body.get("principal_id")
    return OwnerFact(
        owner_id=entity.id,
        owner_kind=str(body.get("owner_kind") or ""),
        principal_id=principal if isinstance(principal, str) else None,
        active=text_of(entity.lifecycle_status) == "active",
    )


def _domain_of(entity: CatalogEntity) -> str:
    return text_of(getattr(entity, "domain_id", None)) or ""


class CatalogSubjectDirectory:
    def __init__(
        self,
        catalog: CatalogRepository,
        revisions: RevisionStore | None = None,
        *,
        monotonic: Callable[[], float] | None = None,
    ) -> None:
        self._catalog = catalog
        self._revisions = revisions
        self._monotonic = monotonic

    def _ctx(
        self,
        scope: IdentityScope,
        domains: tuple[str, ...],
        now: datetime,
        subjects: int,
        secs: float,
    ) -> RuleContext:
        budget = (
            RunBudget.start(subjects, secs)
            if self._monotonic is None
            else RunBudget.start(subjects, secs, clock=self._monotonic)
        )
        return RuleContext(scope=scope, domain_ids=domains, now=now, budget=budget)

    async def _owners(
        self, ctx: RuleContext, entity: CatalogEntity, cache: dict[str, OwnerFact | None]
    ) -> tuple[OwnerFact, ...] | None:
        if entity.entity_type == "owner":
            return (_owner_fact(entity),)
        edges = await node_edges(self._catalog, ctx, entity.id, "out", "owned_by")
        if edges is None:
            return None
        owners: list[OwnerFact] = []
        for owner_id in sorted({e.target_id for e in edges}):
            if owner_id not in cache:
                found = await self._catalog.get_entity(ctx.scope, owner_id)
                cache[owner_id] = None if found is None else _owner_fact(found)
            fact = cache[owner_id]
            if fact is not None:
                owners.append(fact)
        return tuple(owners)

    async def facts(
        self,
        scope: IdentityScope,
        domain_id: str,
        kind: str,
        now: datetime,
        *,
        max_subjects: int = _DEFAULT_SUBJECTS,
        max_seconds: float = _DEFAULT_SECONDS,
    ) -> DirectoryResult:
        subject_type = _SUBJECT_TYPE[kind]
        if domain_id not in scope.allowed_domains:
            return DirectoryResult((), False)
        ctx = self._ctx(scope, (domain_id,), now, max_subjects, max_seconds)
        cache: dict[str, OwnerFact | None] = {}
        found: list[SubjectFact] = []
        cut = False
        async for entity in iter_entities(self._catalog, ctx, [subject_type]):  # type: ignore[list-item]
            owners = await self._owners(ctx, entity, cache)
            if owners is None:
                cut = True
                break
            found.append(
                SubjectFact(
                    subject_id=entity.id,
                    subject_type=subject_type,
                    domain_id=_domain_of(entity),
                    active=text_of(entity.lifecycle_status) == "active",
                    tags=tuple(strings_of(getattr(entity, "tags", None))),
                    owners=owners,
                )
            )
        reason = (
            ctx.budget.reason if ctx.budget.truncated else ("source_truncated" if cut else None)
        )
        return DirectoryResult(tuple(found), cut or ctx.budget.truncated, reason)

    async def fact(
        self, scope: IdentityScope, subject_id: str, now: datetime, *, with_maker: bool = False
    ) -> SubjectFact | None:
        entity = await self._catalog.get_entity(scope, subject_id)
        if entity is None:
            return None
        domain = _domain_of(entity)
        ctx = self._ctx(scope, (domain,), now, 500, 10.0)
        owners = await self._owners(ctx, entity, {})
        if owners is None:
            return None
        maker = await self._maker(scope, entity) if with_maker else None
        return SubjectFact(
            subject_id=entity.id,
            subject_type=entity.entity_type,
            domain_id=domain,
            active=text_of(entity.lifecycle_status) == "active",
            tags=tuple(strings_of(getattr(entity, "tags", None))),
            owners=owners,
            maker=maker,
        )

    async def _maker(self, scope: IdentityScope, entity: CatalogEntity) -> str | None:
        if self._revisions is None:
            return None
        first = await self._revisions.get(scope, entity.id, 1)
        recorded = None if first is None else text_of(first.recorded_by)
        return recorded if isinstance(recorded, str) and _PERSON.fullmatch(recorded) else None
