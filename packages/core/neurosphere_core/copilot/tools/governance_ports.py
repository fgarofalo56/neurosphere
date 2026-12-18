"""Ports of the copilot and MCP governance tools (PRP-116 item 1).

Each port is the narrowest read (or request) the governance tools need, so a tool cannot reach a
write path, a decrypting reader or a key by construction:

* :class:`PolicyReader` and :class:`ViolationReader` are satisfied structurally by PRP-105's
  ``PolicyDefinitionStore`` and ``ViolationStore``; :class:`BindingReader` by its ``BindingStore``.
* :class:`ExceptionRequester` is PRP-105's exception-request service: it opens a HITL
  ``policy_exception`` review and NEVER approves (the reviewer decides in the review queue).
* :class:`InteractionMetadataReader` returns interaction METADATA records. There is no content
  method on it, and the tool projects each record through ``INTERACTION_TOOL_FIELDS`` before
  anything leaves the handler (``content_ref``, principal pseudonyms and finding offsets never do).
* :class:`TrailReader` returns PRP-109's ten-step trail as :class:`GovernanceTrailView` (ids,
  statuses and times; no actor, no content).

No port here has a method that reads, decrypts or unwraps captured content, and this module
imports nothing from the interaction store, the content reader or the crypto package
(``packages/core/tests/copilot_governance_tools/test_no_content_imports.py``).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, Literal, Protocol

from neurosphere_contracts.interactions.v1.interaction_record import InteractionRecord

from neurosphere_core.audit.builders import Channel
from neurosphere_core.auth.scope import Permission, domains_with_permission
from neurosphere_core.copilot.tools.errors import ToolPermissionError
from neurosphere_core.copilot.tools.models import Citation, FreshnessPolicy, ToolRecord, ToolResult
from neurosphere_core.copilot.tools.ports import ActionDrafter
from neurosphere_core.governance.policy import (
    ExceptionRequest,
    ExceptionRequestResult,
    StoredBinding,
    StoredPolicy,
    StoredViolation,
    ViolationFilters,
)
from neurosphere_core.paging import Page, PageRequest
from neurosphere_core.scope import IdentityScope

__all__ = [
    "BindingReader",
    "ExceptionRequester",
    "GovernancePortSource",
    "GovernanceToolContext",
    "GovernanceToolPorts",
    "GovernanceTrailView",
    "InteractionMetadataQuery",
    "InteractionMetadataReader",
    "PolicyReader",
    "Row",
    "TrailReader",
    "TrailStepView",
    "ViolationReader",
    "build_result",
    "in_scope",
    "locate_violation",
    "readable_domains",
    "text_of",
]


class PolicyReader(Protocol):
    """Read side of PRP-105's ``PolicyDefinitionStore`` (customer from the derived scope)."""

    async def get(
        self, customer_id: str, policy_id: str, *, version: int | None = None
    ) -> StoredPolicy | None: ...

    async def list(
        self, customer_id: str, domain_ids: Sequence[str], page: PageRequest
    ) -> Page[StoredPolicy]: ...


class ViolationReader(Protocol):
    """Read side of PRP-105's ``ViolationStore``."""

    async def get(
        self, customer_id: str, domain_id: str, violation_id: str
    ) -> StoredViolation | None: ...

    async def list(
        self, customer_id: str, filters: ViolationFilters, page: PageRequest
    ) -> Page[StoredViolation]: ...


class BindingReader(Protocol):
    """Read side of PRP-105's ``BindingStore`` (bindings are customer-wide ids)."""

    async def get(self, customer_id: str, binding_id: str) -> StoredBinding | None: ...


class ExceptionRequester(Protocol):
    """PRP-105's exception-request service: opens a ``requested`` exception and its HITL item.

    It rechecks ``action.propose`` in the violation's domain itself at call time and never
    approves; there is no approve or decide method on this port.
    """

    async def request(
        self,
        scope: IdentityScope,
        request: ExceptionRequest,
        *,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> ExceptionRequestResult: ...


@dataclass(frozen=True, slots=True)
class InteractionMetadataQuery:
    """Typed filters of ``search_interactions`` (no free text; the window is already bounded)."""

    since: datetime
    until: datetime
    limit: int
    agent_id: str | None = None
    tool_id: str | None = None
    data_asset_id: str | None = None
    detected_category: str | None = None


class InteractionMetadataReader(Protocol):
    """Interaction METADATA in one domain, newest first. No content method exists here."""

    async def search(
        self, scope: IdentityScope, domain_id: str, query: InteractionMetadataQuery
    ) -> Sequence[InteractionRecord]: ...


@dataclass(frozen=True, slots=True)
class TrailStepView:
    """One trail step: status, time, audit ids and source refs (never an actor or content)."""

    step: str
    status: str
    at: str | None
    audit_ids: tuple[str, ...]
    refs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GovernanceTrailView:
    """PRP-109's trail of one violation, as the tools see it."""

    violation_id: str
    domain_id: str
    steps: tuple[TrailStepView, ...]
    complete: bool
    chain_verified: bool
    truncated: bool


class TrailReader(Protocol):
    """Assembles PRP-109's trail of a violation the tool already resolved in scope."""

    async def trail(
        self, scope: IdentityScope, violation: StoredViolation
    ) -> GovernanceTrailView: ...


@dataclass(frozen=True, slots=True)
class GovernanceToolPorts:
    """The governance tool ports bound for one registry. ``None`` leaves the tools that need the
    port unregistered (``governance_specs``)."""

    policies: PolicyReader | None = None
    violations: ViolationReader | None = None
    bindings: BindingReader | None = None
    exceptions: ExceptionRequester | None = None
    interactions: InteractionMetadataReader | None = None
    trail: TrailReader | None = None


GovernancePortSource = Callable[[], GovernanceToolPorts | None]
"""Resolves the ports when a registry is built (per copilot turn); ``None`` = component off."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class GovernanceToolContext:
    """What the governance tools are built with (bound per registry, never from a model).

    ``channel`` is the intent and audit channel of the two draft tools (``chat`` for the copilot,
    ``mcp`` for the MCP server); ``correlation_id`` ties their audit records to the turn or call.
    """

    ports: GovernanceToolPorts
    channel: Literal["chat", "mcp"]
    correlation_id: str
    drafter: ActionDrafter | None = None
    clock: Callable[[], datetime] = _utc_now
    freshness: FreshnessPolicy = field(default_factory=FreshnessPolicy)


# -- helpers shared by the read and draft handlers ---------------------------------------------

_MAX_DOMAINS: Final = 100

Row = tuple[str, str, str, "str | None", dict[str, Any]]
"""(record_id, kind, source, as_of, data) of one returned record and its citation."""


def text_of(value: object) -> str | None:
    """Unwrap nested contract ``RootModel`` values (``CanonicalId(root=CanonicalId(...))``)."""
    seen = 0
    while hasattr(value, "root") and seen < 8:
        value = getattr(value, "root")  # noqa: B009 - unwrapping nested RootModels
        seen += 1
    if value is None:
        return None
    return value if isinstance(value, str) else str(value)


def readable_domains(
    scope: IdentityScope, permission: Permission, now: datetime
) -> tuple[str, ...]:
    """The domains ``permission`` is held in; none -> ``ToolPermissionError`` (refused, audited)."""
    domains = domains_with_permission(scope, permission, now=now)
    if not domains:
        raise ToolPermissionError(permission.value)
    return tuple(sorted(domains))[:_MAX_DOMAINS]


def in_scope(scope: IdentityScope, cloud: object, customer: object, domain: object) -> bool:
    """The record's cloud and customer are the caller's and its domain is in the scope."""
    return (
        text_of(cloud) == scope.cloud
        and text_of(customer) == scope.customer_id
        and text_of(domain) in scope.allowed_domains
    )


def build_result(
    ctx: GovernanceToolContext,
    tool: str,
    rows: Sequence[Row],
    domains: Sequence[str],
    *,
    truncated: bool,
) -> ToolResult:
    """Records and citations from the same rows; ``domains`` feed the tool-call audit."""
    now = ctx.clock()
    return ToolResult(
        tool=tool,
        records=tuple(ToolRecord(record_id=r[0], kind=r[1], data=r[4]) for r in rows),
        citations=tuple(
            Citation(
                record_id=r[0],
                kind=r[1],
                source=r[2],
                as_of=r[3],
                freshness=ctx.freshness.state(r[3], now),
            )
            for r in rows
        ),
        truncated=truncated,
        domain_ids=tuple(sorted(set(domains))),
    )


async def locate_violation(
    violations: ViolationReader,
    scope: IdentityScope,
    domains: Sequence[str],
    violation_id: str,
) -> StoredViolation | None:
    """The violation among ``domains`` (cloud, customer and domain rechecked); else ``None``.

    A violation of another customer, cloud or an unreadable domain is exactly as absent as an
    unknown id.
    """
    for domain in domains:
        stored = await violations.get(scope.customer_id, domain, violation_id)
        if stored is None:
            continue
        violation = stored.violation
        if (
            in_scope(scope, violation.cloud, violation.customer_id, violation.domain_id)
            and text_of(violation.domain_id) == domain
            and text_of(violation.violation_id) == violation_id
        ):
            return stored
    return None
