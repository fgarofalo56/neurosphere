"""``FoundryDiscoveryPoller``: one tick discovers Foundry agents and deployments into the catalog.

Per configured project the connector lists agents and model deployments. Each becomes a ``draft``
catalog entity marked ``attributes.discovered_from = "foundry"``, created ONLY if absent: an
existing entity (curated, declared or telemetry-discovered) is never read back into an update,
so a re-poll never overwrites a steward's work. A create race is success (same as the telemetry
projection). Canonical ids: ``{cloud}:{customer}:foundry:model_deployment:{deployment}`` (the
scheme PRP-17 swap targets use) and ``{cloud}:{customer}:foundry:agent:{project}.{agent}``.

Capabilities the cloud's matrix lists as unavailable (Government) are logged as ``unavailable``
and kept in ``last_status``; no catalog entity is ever created for a capability.

An upstream failure (429, 5xx, auth) never raises out of :meth:`tick`: it is logged, recorded in
``last_status`` and the next tick retries. A store outage propagates so the supervisor restarts
the role, the same as ``gateway_poll``.

Collisions: a deployment id carries no project, so two projects with a deployment of the same
name map to one entity. The first created wins and nothing is modified; the second is counted
in ``TickStats.collisions`` and logged once per tick (project names only). The id scheme is
unchanged on purpose (PRP-17 swap targets use it; a project-qualified id is a follow-up).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, Protocol, cast

from neurosphere_connector_foundry import (
    CapabilityStatus,
    DiscoveredAgent,
    DiscoveredDeployment,
    DiscoveryResult,
)
from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.catalog.v1.model_deployment import ModelDeployment
from neurosphere_core.agent_identity import agent_alias_key, declare_agent_alias
from neurosphere_core.catalog.protocol import CatalogEntity, CatalogRepository
from neurosphere_core.catalog.rules import format_timestamp
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError
from neurosphere_core.sources_status import WORKER_DOMAIN_ACCESS_MISSING
from pydantic import ValidationError

from neurosphere_workers.projections.catalog.scope import ScopeProvider

__all__ = [
    "DISCOVERED_FROM",
    "DiscoveryPort",
    "FoundryDiscoveryPoller",
    "ProjectTarget",
    "TickStats",
]

logger = logging.getLogger("neurosphere.workers.foundry_discovery")

DISCOVERED_FROM: Final = "foundry"
_ID_SEGMENT: Final = re.compile(r"[a-z0-9._/=-]+")
_TOKEN: Final = re.compile(r"[a-z0-9][a-z0-9._-]*")
_NAME_MAX: Final = 256


class DiscoveryPort(Protocol):
    async def discover(self) -> DiscoveryResult: ...


@dataclass(frozen=True, slots=True)
class ProjectTarget:
    """One configured project and the connector that reads it."""

    project: str
    connector: DiscoveryPort


@dataclass(slots=True)
class TickStats:
    created: int = 0
    existing: int = 0
    skipped_invalid: int = 0
    projects_failed: int = 0
    #: Deployments whose id already belongs to an entity discovered from another project.
    collisions: int = 0
    #: ``(this project, project that owns the entity)`` pairs for the tick log.
    collision_projects: list[tuple[str, str]] = field(
        default_factory=lambda: list[tuple[str, str]]()
    )
    #: PRP-137: ``external_id`` aliases written for discovered agents (created or repointed).
    aliases_declared: int = 0
    aliases_unchanged: int = 0
    #: The key was already actively aliased to a different agent; nothing was changed.
    alias_collisions: int = 0
    #: Alias writes that failed or were refused, by reason code (an exception class name).
    alias_refused: dict[str, int] = field(default_factory=lambda: dict[str, int]())
    #: Per project: ``ok`` / ``partial`` / ``failed:<ErrorClass>``.
    status: dict[str, str] = field(default_factory=lambda: dict[str, str]())
    #: Per project: capabilities documented as unavailable in this cloud (never empty-as-none).
    unavailable: dict[str, tuple[str, ...]] = field(
        default_factory=lambda: dict[str, tuple[str, ...]]()
    )


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _segment(value: str | None) -> str | None:
    """A lowercase canonical-id segment, or None when the value cannot form one."""
    if value is None:
        return None
    lowered = value.strip().lower()
    return lowered if _ID_SEGMENT.fullmatch(lowered) else None


def _token(value: str | None) -> str:
    lowered = (value or "").strip().lower()
    return lowered if _TOKEN.fullmatch(lowered) and len(lowered) <= 128 else "unknown"


class FoundryDiscoveryPoller:
    def __init__(
        self,
        *,
        targets: Sequence[ProjectTarget],
        repository: CatalogRepository,
        scope_provider: ScopeProvider,
        customer_id: str,
        domain_id: str,
        cloud: str,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        if not domain_id.startswith(f"{cloud}:{customer_id}:"):
            # Fails closed at build: a domain outside the runtime cloud and customer would be a
            # cross-boundary write target.
            raise InvalidSchemaError(
                "The discovery domain id must start with the runtime cloud and customer.",
                reason="foundry_discovery_domain_mismatch",
            )
        self._targets = tuple(targets)
        self._repo = repository
        self._scopes = scope_provider
        self._customer = customer_id
        self._domain = domain_id
        self._cloud = cloud
        self._clock = clock
        self.last_status = TickStats()

    async def tick(self) -> None:
        stats = TickStats()
        scope = await self._scopes.get()
        if self._domain not in scope.allowed_domains:
            # The projection would drop (or the catalog refuse) every write: name the cause so
            # the admin console shows a fixable reason instead of a generic tick error.
            raise ForbiddenError(
                "the ingestion worker has no access to the connector domain",
                reason=WORKER_DOMAIN_ACCESS_MISSING,
            )
        now_text = format_timestamp(self._clock())
        for target in self._targets:
            await self._one(scope, target, now_text, stats)
        self.last_status = stats
        logger.info(
            "foundry discovery tick",
            extra={
                "event": "worker.foundry_discovery_tick",
                "entities_created": stats.created,
                "entities_existing": stats.existing,
                "skipped_invalid": stats.skipped_invalid,
                "projects_failed": stats.projects_failed,
                "collisions": stats.collisions,
                "aliases_declared": stats.aliases_declared,
                "aliases_unchanged": stats.aliases_unchanged,
                "alias_collisions": stats.alias_collisions,
                "alias_refused": dict(stats.alias_refused),
            },
        )
        if stats.collisions:
            logger.warning(
                "foundry deployment name collisions across projects (first created kept)",
                extra={
                    "event": "worker.foundry_discovery_collisions",
                    "collisions": stats.collisions,
                    "projects": sorted({f"{a}<-{b}" for a, b in stats.collision_projects}),
                },
            )

    async def _one(
        self, scope: Any, target: ProjectTarget, now_text: str, stats: TickStats
    ) -> None:
        try:
            result = await target.connector.discover()
        except Exception as exc:  # upstream 429/5xx/auth must never crash the role
            stats.projects_failed += 1
            stats.status[target.project] = f"failed:{type(exc).__name__}"[:64]
            logger.warning(
                "foundry discovery failed; next tick retries",
                extra={
                    "event": "worker.foundry_discovery_failed",
                    "project": target.project,
                    "error": type(exc).__name__,
                },
            )
            return
        unavailable = tuple(
            c.capability for c in result.capabilities if c.status is CapabilityStatus.UNAVAILABLE
        )
        stats.unavailable[target.project] = unavailable
        partial = bool(
            result.failed_sources or result.agents_truncated or result.deployments_truncated
        )
        stats.status[target.project] = "partial" if partial else "ok"
        # Debug only: capability and source names come from the service, not from us.
        logger.debug(
            "foundry capabilities",
            extra={
                "event": "worker.foundry_discovery_capabilities",
                "project": target.project,
                "unavailable": list(unavailable),
                "failed_sources": dict(result.failed_sources),
            },
        )
        for agent in result.agents or []:  # None = unknown (call failed): nothing to create
            entity = self._agent(target.project, agent, now_text)
            await self._ensure(scope, entity, stats, None)
            if entity is not None and agent.id is not None:
                await self._alias(scope, entity.id, agent.id[:512], stats)
        for deployment in result.deployments or []:
            await self._ensure(
                scope,
                self._deployment(target.project, deployment, now_text),
                stats,
                target.project,
            )

    async def _alias(self, scope: Any, agent_id: str, external_id: str, stats: TickStats) -> None:
        """PRP-137: make the discovered external id resolve to the discovered agent.

        Never raises: a key already actively aliased to a different agent is a counted collision
        (never repointed here, that is a steward decision), and any failed or refused write is
        counted by reason code. The next tick retries.
        """
        try:
            current = await self._repo.resolve_alias(
                scope, agent_alias_key(DISCOVERED_FROM, external_id)
            )
            if current is not None and current != agent_id:
                stats.alias_collisions += 1
                logger.warning(
                    "foundry agent external id is already aliased to another agent",
                    extra={"event": "worker.foundry_discovery_alias_collision"},
                )
                return
            declared = await declare_agent_alias(
                self._repo,
                scope,
                source_id=DISCOVERED_FROM,
                external_agent_id=external_id,
                target_agent_id=agent_id,
                method="import",
                clock=self._clock,
            )
        except Exception as exc:
            reason = type(exc).__name__[:64]
            stats.alias_refused[reason] = stats.alias_refused.get(reason, 0) + 1
            logger.warning(
                "foundry agent alias not written",
                extra={"event": "worker.foundry_discovery_alias_refused", "reason": reason},
            )
            return
        if declared.outcome == "unchanged":
            stats.aliases_unchanged += 1
        else:
            stats.aliases_declared += 1

    def _base(
        self, entity_id: str, entity_type: str, now_text: str, project: str
    ) -> dict[str, Any]:
        return {
            "schema_version": "1.0.0",
            "id": entity_id,
            "entity_type": entity_type,
            "version": 1,
            "etag": "pending",  # the repository assigns the real ETag
            "lifecycle_status": "draft",
            "created_at": now_text,
            "updated_at": now_text,
            "cloud": self._cloud,
            "customer_id": self._customer,
            "domain_id": self._domain,
            "attributes": {"discovered_from": DISCOVERED_FROM, "foundry_project": project[:256]},
        }

    def _agent(self, project: str, raw: DiscoveredAgent, now_text: str) -> CatalogEntity | None:
        label = raw.name or raw.id
        name = _segment(label)
        proj = _segment(project.replace("/", "."))
        if label is None or name is None or proj is None:
            return None
        entity_id = f"{self._cloud}:{self._customer}:foundry:agent:{proj}.{name}"
        doc = self._base(entity_id, "agent", now_text, project)
        doc.update(
            display_name=label[:_NAME_MAX],
            agent_kind="unknown",
            platform="foundry",
            source_id="foundry",
        )
        if raw.id is not None:
            doc["external_agent_id"] = raw.id[:512]
        return _validated(Agent, doc)

    def _deployment(
        self, _project: str, raw: DiscoveredDeployment, now_text: str
    ) -> CatalogEntity | None:
        name = _segment(raw.name)
        if raw.name is None or name is None:
            return None
        entity_id = f"{self._cloud}:{self._customer}:foundry:model_deployment:{name}"
        doc = self._base(entity_id, "model_deployment", now_text, _project)
        sku = raw.sku.get("name") if raw.sku else None
        doc.update(
            provider=_token(raw.model_publisher),
            model_name=(raw.model_name or "unknown")[:_NAME_MAX],
            deployment_name=raw.name[:_NAME_MAX],
        )
        if raw.model_version:
            doc["model_version"] = raw.model_version[:128]
        if isinstance(sku, str) and sku:
            doc["sku"] = sku[:128]
        return _validated(ModelDeployment, doc)

    async def _ensure(
        self,
        scope: Any,
        entity: CatalogEntity | None,
        stats: TickStats,
        collision_project: str | None,
    ) -> None:
        """Create-if-absent. Never updates; a create race counts as existing.

        With ``collision_project`` set, an existing entity discovered from a different project is
        also counted as a collision (it is never modified).
        """
        if entity is None:
            stats.skipped_invalid += 1
            return
        entity_id: str = entity.id
        found = await self._repo.get_entity(scope, entity_id)
        if found is not None:
            stats.existing += 1
            if collision_project is not None:
                owner = _owner_project(found)
                if owner is not None and owner != collision_project[:256]:
                    stats.collisions += 1
                    stats.collision_projects.append((collision_project, owner))
            return
        try:
            await self._repo.create_entity(scope, entity)
            stats.created += 1
        except InvalidSchemaError:
            if await self._repo.get_entity(scope, entity_id) is None:
                raise
            stats.existing += 1


def _owner_project(entity: Any) -> str | None:
    """The project an existing entity was discovered from; None for curated or foreign ones."""
    root = getattr(getattr(entity, "attributes", None), "root", None)
    if not isinstance(root, dict):
        return None
    attrs = cast("dict[str, Any]", root)
    if attrs.get("discovered_from") != DISCOVERED_FROM:
        return None
    project = attrs.get("foundry_project")
    return project if isinstance(project, str) else None


def _validated(model: Any, doc: Mapping[str, Any]) -> CatalogEntity | None:
    try:
        return model.model_validate(dict(doc))
    except ValidationError:
        return None
