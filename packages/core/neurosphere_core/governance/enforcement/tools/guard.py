"""The policy tool guard (PRP-113): PRP-105's ``decide`` in front of NeuroSphere's own tool calls.

:class:`PolicyToolGuard` implements the copilot registry's :class:`ToolDecisionHook` for point
``tool_call`` (copilot) or ``mcp_server`` (the NeuroSphere MCP server), and backs
:class:`~.mcp_client.McpClientGuard` for point ``mcp_client`` (outbound calls to registered
external servers). Every call is decided at invoke time; nothing caches a decision.

Per call, in order:

1. The bindings of the point (``BindingStore.list(customer, point=...)``) come from an in-memory
   cache refreshed once per decision cache lifetime (``PolicyDecider.ttl_seconds()``). A binding
   is RELEVANT when its domain is one the caller's server-derived scope covers (a domain in
   ``allowed_domains``; a customer-wide binding through any non-control domain), its mode is not
   ``off`` and its ``target`` is null or names one of the call's subject ids. No relevant binding
   -> ``allow`` with no decision and no I/O (the call behaves exactly as before PRP-113).
2. Otherwise the subject's ``reads`` / ``writes`` edges give the data assets (cached per scope
   hash and subject for the same lifetime) and :meth:`PolicyDecider.decide_detail` answers: one
   request per access mode that has assets (at most 20 each), else one with no assets. The
   decider reads only its in-memory snapshot and, through :class:`CachedEntityReads`, catalog
   entities cached per scope hash.
3. ``deny`` -> the call is refused (``policy_denied``, policy and rule ids only). An audit-mode
   would-deny runs the call. Both write one ``govpolicy.decide`` audit record through the
   injected :class:`ToolGuardRecorder` (ids and codes, never arguments). ``allow`` is counted.
   An approved, unexpired PRP-105 exception turns a match into ``allow``; its id is on the
   :class:`ToolDecision`.

Failure modes (owner decision GD-22, clarification 2): when the binding store cannot be read and
no binding list was ever loaded, or the list is older than twice the lifetime, or the decider
raises, answers ``snapshot_unavailable``, or keeps answering ``stale_snapshot`` for longer than
the lifetime, the decision is UNAVAILABLE. Then an ``enforce`` binding (or no known binding
list at all) DENIES with ``policy_unavailable`` (fail closed inside NeuroSphere's own process),
and ``audit`` bindings allow and count ``tool_guard_degraded``. Nothing raises into the caller.

The decision uses only the server-derived ``IdentityScope`` and the tool NAME: no argument
reaches the request, the record, a log line or a counter label, and ``decide`` never considers a
policy, exception or subject outside the scope.
"""

from __future__ import annotations

import asyncio
import builtins
import logging
import uuid
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal, Protocol, cast, runtime_checkable

from neurosphere_core.audit import AuditContext, AuditRepository, build_after, make_subject
from neurosphere_core.audit.builders import Channel
from neurosphere_core.auth.scope.permissions import customer_control_domain_id
from neurosphere_core.catalog.protocol import CatalogEntity, CatalogRepository
from neurosphere_core.copilot.tools.registry import ToolDecision
from neurosphere_core.governance.enforcement.tools.subject import (
    GuardSubject,
    builtin_tool_subject,
)
from neurosphere_core.governance.policy.decide import (
    SNAPSHOT_UNAVAILABLE,
    STALE_SNAPSHOT,
    PolicyDecider,
    PolicyDecision,
)
from neurosphere_core.governance.policy.ids import governance_policy_chain_id
from neurosphere_core.governance.policy.models import (
    EnforcementBinding,
    PolicyDecisionRequest,
)
from neurosphere_core.governance.policy.rules.base import RuleContext, RunBudget
from neurosphere_core.governance.policy.rules.scan import node_edges
from neurosphere_core.governance.policy.store import StoredBinding
from neurosphere_core.scope import IdentityScope

__all__ = [
    "MAX_ASSETS_PER_REQUEST",
    "MAX_RECENT_DECISIONS",
    "NO_BINDING",
    "OPERATION_DECIDE",
    "POLICY_DENIED",
    "POLICY_UNAVAILABLE",
    "AuditToolGuardRecorder",
    "CachedEntityReads",
    "DecisionEntry",
    "GuardPoint",
    "PointBindingReader",
    "PolicyToolGuard",
    "ToolGuardCounters",
    "ToolGuardRecord",
    "ToolGuardRecorder",
]

OPERATION_DECIDE: Final = "govpolicy.decide"
POLICY_DENIED: Final = "policy_denied"
POLICY_UNAVAILABLE: Final = "policy_unavailable"
NO_BINDING: Final = "no_binding"
POLICY_AUDIT: Final = "policy_audit"
EXCEPTION_APPLIED: Final = "exception_applied"
POLICY_ALLOWED: Final = "policy_allowed"
DEGRADED_ALLOWED: Final = "tool_guard_degraded"

#: The contract cap on ``data_asset_ids`` per request.
MAX_ASSETS_PER_REQUEST: Final = 20
#: Decisions the in-process summary keeps (newest win).
MAX_RECENT_DECISIONS: Final = 10_000
#: Cached entities and asset lists per guard (oldest dropped first).
MAX_CACHE_ENTRIES: Final = 4096
#: Seconds between binding refresh attempts after a failure.
REFRESH_RETRY_SECONDS: Final = 5.0
_EDGE_BUDGET_SUBJECTS: Final = 200
_EDGE_BUDGET_SECONDS: Final = 2.0
_MAX_DETAIL: Final = 128

GuardPoint = Literal["tool_call", "mcp_server", "mcp_client"]
Effect = Literal["allow", "audit", "deny"]
Clock = Callable[[], datetime]

_log = logging.getLogger("neurosphere.governance.tool_guard")


def _utc_now() -> datetime:
    return datetime.now(UTC)


# --- ports ---------------------------------------------------------------------------------------


@runtime_checkable
class PointBindingReader(Protocol):
    """The ``BindingStore`` read the guard uses (bindings of one point)."""

    async def list(
        self, customer_id: str, *, point: str | None = None
    ) -> builtins.list[StoredBinding]: ...


@dataclass(frozen=True, slots=True)
class ToolGuardRecord:
    """What one ``govpolicy.decide`` record says about a guarded call (ids and codes only)."""

    decision_id: str
    point: GuardPoint
    subject: GuardSubject
    effect: Effect
    reason: str
    policy_ids: tuple[str, ...]
    rule_ids: tuple[str, ...]
    exception_ids: tuple[str, ...]
    degraded: bool


@runtime_checkable
class ToolGuardRecorder(Protocol):
    """Writes ``govpolicy.decide`` for a ``deny`` and an audit-mode would-deny."""

    async def record(self, scope: IdentityScope, record: ToolGuardRecord) -> None: ...


def _detail(record: ToolGuardRecord) -> str:
    """``effect=<e>:point=<p>:rules=<id>=<id>...`` bounded to the audit detail pattern."""
    head = f"effect={record.effect}:point={record.point}"
    if record.reason == POLICY_UNAVAILABLE:
        return head + ":reason=policy_unavailable"
    detail = head + ":rules="
    kept: list[str] = []
    for rule_id in record.rule_ids:
        candidate = detail + "=".join([*kept, rule_id])
        if len(candidate) > _MAX_DETAIL:
            break
        kept.append(rule_id)
    return detail + "=".join(kept) if kept else head


class AuditToolGuardRecorder:
    """:class:`ToolGuardRecorder` over the audit repository.

    One ``after`` record on ``<customer>.governance-policy``, operation ``govpolicy.decide``,
    subject the tool (or server) canonical id, detail ``effect=...:point=...:rules=...``, and a
    state digest over the effect, point, policy, rule and exception ids. Never an argument.
    """

    def __init__(self, audit: AuditRepository, *, channel: Channel | None = None) -> None:
        self._audit = audit
        self._channel: Channel | None = channel

    async def record(self, scope: IdentityScope, record: ToolGuardRecord) -> None:
        subject = make_subject(
            record.subject.primary_id,
            record.subject.entity_type,
            state={
                "effect": record.effect,
                "reason": record.reason,
                "decision_point": record.point,
                "policy_ids": list(record.policy_ids),
                "rule_ids": list(record.rule_ids),
                "exception_ids": list(record.exception_ids),
                "degraded": record.degraded,
            },
        )
        channel: Channel | None = self._channel
        if channel is None:
            channel = "chat" if record.point == "tool_call" else "mcp"
        ctx = AuditContext.from_scope(
            scope,
            correlation_id="govpolicy-decide-" + record.decision_id.replace("-", ""),
            operation=OPERATION_DECIDE,
            channel=channel,
        )
        await self._audit.append(
            governance_policy_chain_id(scope.customer_id),
            build_after(ctx, subject, result="succeeded", verified=False, detail=_detail(record)),
        )


# --- counters and the in-process summary ---------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DecisionEntry:
    """One guarded decision for the summary route (no arguments, no subject beyond the name)."""

    at: datetime
    cloud: str
    customer_id: str
    point: GuardPoint
    tool: str
    effect: Effect
    domain_ids: frozenset[str]


@dataclass
class ToolGuardCounters:
    """``tool_guard_decisions_total{effect,point}`` and ``tool_guard_degraded_total``.

    Process-local, like the other in-process counters; ``recent`` keeps the newest
    :data:`MAX_RECENT_DECISIONS` guarded decisions (those where a binding applied) for the
    last-24-hours summary.
    """

    decisions: dict[tuple[str, str], int] = field(default_factory=dict)
    degraded: int = 0
    recent: deque[DecisionEntry] = field(default_factory=lambda: deque(maxlen=MAX_RECENT_DECISIONS))

    def count(self, effect: str, point: str) -> None:
        key = (effect, point)
        self.decisions[key] = self.decisions.get(key, 0) + 1

    @property
    def decisions_total(self) -> int:
        return sum(self.decisions.values())

    def snapshot(self) -> dict[str, Any]:
        return {
            "tool_guard_decisions_total": {
                f"{effect}|{point}": n for (effect, point), n in sorted(self.decisions.items())
            },
            "tool_guard_degraded_total": self.degraded,
        }

    def entries_since(self, since: datetime) -> list[DecisionEntry]:
        return [e for e in list(self.recent) if e.at >= since]


# --- catalog read cache --------------------------------------------------------------------------


class CachedEntityReads:
    """A :class:`CatalogRepository` view that caches ``get_entity`` per scope hash and id.

    Used only by the guard's own :class:`PolicyDecider`, so a warm cache makes a decision
    without catalog I/O. Entries live for the decision cache lifetime; the scope hash is part of
    the key, so a narrower scope never reads a wider scope's answer. Everything else is passed
    through unchanged.
    """

    def __init__(
        self,
        inner: CatalogRepository,
        *,
        ttl: Callable[[], int],
        clock: Clock = _utc_now,
        max_entries: int = MAX_CACHE_ENTRIES,
    ) -> None:
        self._inner = inner
        self._ttl = ttl
        self._clock = clock
        self._max = max_entries
        self._cache: dict[tuple[str, str], tuple[datetime, CatalogEntity | None]] = {}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def get_entity(self, scope: IdentityScope, entity_id: str) -> CatalogEntity | None:
        key = (scope.scope_hash, entity_id)
        now = self._clock()
        hit = self._cache.get(key)
        if hit is not None and (now - hit[0]).total_seconds() < self._ttl():
            return hit[1]
        entity = await self._inner.get_entity(scope, entity_id)
        if len(self._cache) >= self._max:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = (now, entity)
        return entity

    def as_repository(self) -> CatalogRepository:
        return cast(CatalogRepository, self)


# --- the guard -----------------------------------------------------------------------------------


@dataclass
class _BindingEntry:
    bindings: tuple[EnforcementBinding, ...] | None = None
    loaded_at: datetime | None = None
    failed_at: datetime | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


@dataclass(frozen=True, slots=True)
class _Assets:
    read: tuple[str, ...]
    write: tuple[str, ...]


class _DecisionUnavailableError(Exception):
    """The decision could not be made (private; mapped to the mode rules, never raised out)."""


def _mode(binding: EnforcementBinding) -> str:
    return binding.mode.root if binding.mode is not None else "audit"


def _merge(decisions: Sequence[PolicyDecision]) -> tuple[Effect, tuple[str, ...], tuple[str, ...]]:
    effects = {d.response.effect for d in decisions}
    effect: Effect = "deny" if "deny" in effects else "audit" if "audit" in effects else "allow"
    policies: dict[str, None] = {}
    rules: dict[str, None] = {}
    for decision in decisions:
        for match in decision.response.matches:
            if match.effect == effect and effect != "allow":
                policies[match.policy_id.root] = None
                rules[match.rule_id.root] = None
    return effect, tuple(policies), tuple(rules)


class PolicyToolGuard:
    """Decides one tool call at one point (see the module docstring)."""

    def __init__(
        self,
        decider: PolicyDecider,
        bindings: PointBindingReader,
        *,
        point: GuardPoint,
        catalog: CatalogRepository | None = None,
        recorder: ToolGuardRecorder | None = None,
        counters: ToolGuardCounters | None = None,
        clock: Clock = _utc_now,
        retry_seconds: float = REFRESH_RETRY_SECONDS,
    ) -> None:
        self._decider = decider
        self._bindings = bindings
        self._point: GuardPoint = point
        self._catalog = catalog
        self._recorder = recorder
        self.counters = counters if counters is not None else ToolGuardCounters()
        self._clock = clock
        self._retry = timedelta(seconds=max(0.0, retry_seconds))
        self._entries: dict[tuple[str, str], _BindingEntry] = {}
        self._assets: dict[tuple[str, str], tuple[datetime, _Assets]] = {}
        self._last_fresh: dict[tuple[str, str], datetime] = {}

    @property
    def point(self) -> GuardPoint:
        return self._point

    # -- ToolDecisionHook ------------------------------------------------------------------------

    async def before_invoke(self, spec_name: str, scope: IdentityScope) -> ToolDecision:
        """The copilot / MCP-server hook: decide the built-in tool ``spec_name`` for ``scope``."""
        return await self.decide_subject(
            scope, builtin_tool_subject(scope.cloud, scope.customer_id, spec_name)
        )

    # -- the decision ----------------------------------------------------------------------------

    async def decide_subject(self, scope: IdentityScope, subject: GuardSubject) -> ToolDecision:
        """Decide one call. Never raises: every failure maps to the mode rules."""
        now = self._clock()
        try:
            return await self._decide(scope, subject, now)
        except Exception as exc:  # the guard never raises into the copilot stream or MCP session
            _log.warning("tool_guard_failed point=%s reason=%s", self._point, type(exc).__name__)
            self.counters.count("deny", self._point)
            return ToolDecision(effect="deny", reason=POLICY_UNAVAILABLE, degraded=True)

    async def _decide(
        self, scope: IdentityScope, subject: GuardSubject, now: datetime
    ) -> ToolDecision:
        ttl = self._decider.ttl_seconds()
        known, stale = await self._point_bindings(scope, now, ttl)
        if known is None:
            # Nothing was ever loaded: which bindings exist is unknown, so fail closed.
            return await self._unavailable(scope, subject, now, (), unknown=True)
        relevant = self._relevant(known, scope, subject)
        if not relevant:
            self.counters.count("allow", self._point)
            return ToolDecision(effect="allow", reason=NO_BINDING, degraded=stale)
        if stale:
            return await self._unavailable(scope, subject, now, relevant)
        try:
            decisions = await self._decisions(scope, subject, now, ttl)
        except _DecisionUnavailableError:
            return await self._unavailable(scope, subject, now, relevant)
        return await self._resolve(scope, subject, now, relevant, decisions)

    # -- bindings --------------------------------------------------------------------------------

    async def _point_bindings(
        self, scope: IdentityScope, now: datetime, ttl: int
    ) -> tuple[tuple[EnforcementBinding, ...] | None, bool]:
        """The point's bindings for the scope's customer and whether they are too old to trust."""
        key = (scope.cloud, scope.customer_id)
        entry = self._entries.setdefault(key, _BindingEntry())
        if not self._due(entry, now, ttl):
            return entry.bindings, False
        async with entry.lock:
            if not self._due(entry, now, ttl):
                return entry.bindings, False
            retry = entry.failed_at is not None and now - entry.failed_at < self._retry
            if not retry:
                try:
                    stored = await self._bindings.list(scope.customer_id, point=self._point)
                except Exception as exc:
                    _log.warning(
                        "tool_guard_bindings_failed point=%s reason=%s",
                        self._point,
                        type(exc).__name__,
                    )
                    entry.failed_at = now
                else:
                    entry.bindings = tuple(
                        s.binding
                        for s in stored
                        if not s.retired and s.binding.point.root == self._point
                    )
                    entry.loaded_at = now
                    entry.failed_at = None
                    return entry.bindings, False
            too_old = entry.loaded_at is None or (now - entry.loaded_at).total_seconds() > 2 * ttl
            return entry.bindings, too_old

    @staticmethod
    def _due(entry: _BindingEntry, now: datetime, ttl: int) -> bool:
        if entry.bindings is None or entry.loaded_at is None:
            return True
        age = (now - entry.loaded_at).total_seconds()
        return age < 0 or age >= ttl

    @staticmethod
    def _relevant(
        bindings: Iterable[EnforcementBinding], scope: IdentityScope, subject: GuardSubject
    ) -> tuple[EnforcementBinding, ...]:
        visible = set(scope.allowed_domains)
        control = customer_control_domain_id(scope.cloud, scope.customer_id)
        wide = bool(visible - {control})
        targets = subject.ids
        out: list[EnforcementBinding] = []
        for binding in bindings:
            if binding.cloud.root != scope.cloud or binding.customer_id.root != scope.customer_id:
                continue
            domain = binding.domain_id.root
            if not ((domain == control and wide) or (domain != control and domain in visible)):
                continue
            if binding.target is not None and binding.target.canonical_id not in targets:
                continue
            if _mode(binding) == "off":
                continue
            out.append(binding)
        return tuple(sorted(out, key=lambda b: b.binding_id.root))

    # -- decide ----------------------------------------------------------------------------------

    async def _decisions(
        self, scope: IdentityScope, subject: GuardSubject, now: datetime, ttl: int
    ) -> list[PolicyDecision]:
        assets = await self._subject_assets(scope, subject, now, ttl)
        operation = "mcp_call" if self._point == "mcp_client" else "tool_invoke"
        batches: list[tuple[str | None, tuple[str, ...]]] = [
            (access, ids) for access, ids in (("read", assets.read), ("write", assets.write)) if ids
        ] or [(None, ())]
        out: list[PolicyDecision] = []
        key = (scope.cloud, scope.customer_id)
        for access, ids in batches:
            body: dict[str, Any] = {
                "schema_version": "1.2.0",
                "decision_point": self._point,
                "operation": operation,
                "tool_id": subject.tool_id,
                "mcp_server_id": subject.mcp_server_id,
                "data_asset_ids": list(ids[:MAX_ASSETS_PER_REQUEST]),
                "access": access,
            }
            request = PolicyDecisionRequest.model_validate(body)
            try:
                decision = await self._decider.decide_detail(scope, request, now=now)
            except Exception as exc:
                _log.warning(
                    "tool_guard_decide_failed point=%s reason=%s",
                    self._point,
                    type(exc).__name__,
                )
                raise _DecisionUnavailableError from None
            codes = {c.root for c in decision.response.reason_codes}
            if SNAPSHOT_UNAVAILABLE in codes:
                raise _DecisionUnavailableError
            if STALE_SNAPSHOT in codes:
                fresh = self._last_fresh.get(key)
                # The snapshot is at most one lifetime older than the last fresh answer, so past
                # one lifetime since then it may be older than twice the lifetime: unavailable.
                if fresh is None or (now - fresh).total_seconds() > ttl:
                    raise _DecisionUnavailableError
            else:
                self._last_fresh[key] = now
            out.append(decision)
        return out

    async def _subject_assets(
        self, scope: IdentityScope, subject: GuardSubject, now: datetime, ttl: int
    ) -> _Assets:
        """``reads`` / ``writes`` targets of the tool, cached per scope hash and subject."""
        if self._catalog is None or subject.tool_id is None:
            return _Assets((), ())
        key = (scope.scope_hash, subject.tool_id)
        hit = self._assets.get(key)
        if hit is not None and (now - hit[0]).total_seconds() < ttl:
            return hit[1]
        ctx = RuleContext(
            scope=scope,
            domain_ids=scope.allowed_domains,
            now=now,
            budget=RunBudget.start(_EDGE_BUDGET_SUBJECTS, _EDGE_BUDGET_SECONDS),
        )
        found: dict[str, tuple[str, ...]] = {}
        for relation in ("reads", "writes"):
            try:
                edges = await node_edges(self._catalog, ctx, subject.tool_id, "out", relation)
            except Exception as exc:
                _log.warning(
                    "tool_guard_edges_failed point=%s reason=%s", self._point, type(exc).__name__
                )
                raise _DecisionUnavailableError from None
            if edges is None:
                raise _DecisionUnavailableError
            found[relation] = tuple(sorted({e.target_id for e in edges}))
        assets = _Assets(found["reads"], found["writes"])
        if len(self._assets) >= MAX_CACHE_ENTRIES:
            self._assets.pop(next(iter(self._assets)))
        self._assets[key] = (now, assets)
        return assets

    # -- outcomes --------------------------------------------------------------------------------

    def _remember(
        self,
        scope: IdentityScope,
        subject: GuardSubject,
        now: datetime,
        effect: Effect,
        relevant: Sequence[EnforcementBinding],
    ) -> None:
        self.counters.count(effect, self._point)
        self.counters.recent.append(
            DecisionEntry(
                at=now,
                cloud=scope.cloud,
                customer_id=scope.customer_id,
                point=self._point,
                tool=subject.label,
                effect=effect,
                domain_ids=frozenset(b.domain_id.root for b in relevant),
            )
        )

    async def _record(self, scope: IdentityScope, record: ToolGuardRecord) -> None:
        if self._recorder is None:
            return
        try:
            await self._recorder.record(scope, record)
        except Exception as exc:  # the answer never depends on the audit write
            _log.warning(
                "tool_guard_audit_failed point=%s reason=%s", self._point, type(exc).__name__
            )

    async def _resolve(
        self,
        scope: IdentityScope,
        subject: GuardSubject,
        now: datetime,
        relevant: Sequence[EnforcementBinding],
        decisions: Sequence[PolicyDecision],
    ) -> ToolDecision:
        effect, policy_ids, rule_ids = _merge(decisions)
        exceptions = tuple(sorted({e for d in decisions for e in d.applied_exception_ids}))
        degraded = any(d.response.degraded for d in decisions)
        decision_id = decisions[0].response.decision_id.root
        self._remember(scope, subject, now, effect, relevant)
        if effect == "allow":
            reason = EXCEPTION_APPLIED if exceptions else POLICY_ALLOWED
            return ToolDecision(
                effect="allow", reason=reason, exception_ids=exceptions, degraded=degraded
            )
        reason = POLICY_DENIED if effect == "deny" else POLICY_AUDIT
        await self._record(
            scope,
            ToolGuardRecord(
                decision_id=decision_id,
                point=self._point,
                subject=subject,
                effect=effect,
                reason=reason,
                policy_ids=policy_ids,
                rule_ids=rule_ids,
                exception_ids=exceptions,
                degraded=degraded,
            ),
        )
        return ToolDecision(
            effect=effect,
            reason=reason,
            policy_ids=policy_ids,
            rule_ids=rule_ids,
            exception_ids=exceptions,
            degraded=degraded,
        )

    async def _unavailable(
        self,
        scope: IdentityScope,
        subject: GuardSubject,
        now: datetime,
        relevant: Sequence[EnforcementBinding],
        *,
        unknown: bool = False,
    ) -> ToolDecision:
        """GD-22: ``enforce`` (or unknown bindings) denies; ``audit`` allows, counted degraded."""
        self.counters.degraded += 1
        enforce = unknown or any(_mode(b) == "enforce" for b in relevant)
        if not enforce:
            self._remember(scope, subject, now, "allow", relevant)
            return ToolDecision(effect="allow", reason=DEGRADED_ALLOWED, degraded=True)
        self._remember(scope, subject, now, "deny", relevant)
        await self._record(
            scope,
            ToolGuardRecord(
                decision_id=str(uuid.uuid4()),
                point=self._point,
                subject=subject,
                effect="deny",
                reason=POLICY_UNAVAILABLE,
                policy_ids=(),
                rule_ids=(),
                exception_ids=(),
                degraded=True,
            ),
        )
        return ToolDecision(effect="deny", reason=POLICY_UNAVAILABLE, degraded=True)
