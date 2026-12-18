"""Workload policy decisions for producers (PRP-114 item 1, acceptance criteria 1 to 5).

:meth:`DecideService.decide` answers one ``PolicyDecisionRequest`` for an AUTHENTICATED producer
(the route ran ``IngestService.authenticate_producer`` first: 401 and 403 ``cloud_mismatch``
happen there). Order of work, all of it per request:

1. Rate limit: one token of the producer's decision bucket (``limits.py``); 429 ``rate_limited``
   with ``Retry-After``. Ingest tokens are never touched.
2. Fail-open report: a positive ``X-NS-Guard-Fail-Open`` count is recorded (``alerts.py``).
3. Only the ``sdk`` decision point is answered (422 ``decision_point_unsupported`` otherwise): a
   producer must not read the gateway's or the tool guard's bindings through this route.
4. The agent: ONE catalog lookup for every well-formed id (``locate.py``). The agent is
   permitted when the catalog has it in the producer's cloud and customer, it is not retired and
   its ``source_id`` is one of the producer's sources (owner decision GD-26). Otherwise:

   * the id is in the producer's cloud and customer and its source segment is one of the
     producer's sources (the shape the SDK derives for an agent that is not registered yet):
     ``effect: audit``, reason ``agent_not_registered``, no matches, no decider call;
   * anything else (another customer or cloud, a source the producer does not hold, unknown,
     no agent named): 403 ``subject_not_permitted`` with ONE body for every case.

   Both groups read the same whether or not such an agent exists, so neither answer says
   whether an agent the producer may not see exists.
5. The decision scope (``scope.py``): the agent's domain plus the customer-control domain, no
   role, built here and dropped when the call returns (never on ``request.state``).
6. Other request subjects (agent version, tool, MCP server, model deployment, data assets) that
   the decision scope does not find in the agent's domain are removed before matching and
   reported only by count (``subject_out_of_scope``, ``subject_out_of_scope_<n>``).
7. PRP-105's decider answers over the narrowed request (its own decider instance, built without
   an audit recorder: this service writes ``govpolicy.decide`` with the producer, agent, rule
   ids, request ref and correlation id). ``redact_response`` keeps ids only.
8. ``deny`` and audit-mode would-deny write one ``govpolicy.decide`` record; ``allow`` writes none
   and is counted. A failed audit write is counted and logged and never changes the answer
   (PRP-105 rule).

Permission is rechecked on every call: the credential, the producer's current sources (the
registry snapshot the authenticator just read) and the agent's current catalog record are read
per request; nothing about an earlier answer is reused here (the SDK caches answers, the server
does not).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, Final

from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_contracts.policy.v1.policy_decision_request import PolicyDecisionRequest
from neurosphere_contracts.policy.v1.policy_decision_response import PolicyDecisionResponse
from neurosphere_core.agent_identity import slug
from neurosphere_core.audit import AuditContext, AuditRepository, build_after, make_subject
from neurosphere_core.audit.content_guard import GUID
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError, RateLimitedError
from neurosphere_core.governance.policy import (
    PolicyDecider,
    PolicyDecision,
    governance_policy_chain_id,
)
from neurosphere_core.governance.policy.decide import OPERATION_DECIDE
from neurosphere_core.scope import IdentityScope
from pydantic import ValidationError

from neurosphere_api.governance.decide.alerts import FailOpenAlerts
from neurosphere_api.governance.decide.limits import DecideRateLimiter, EnforcementSettings
from neurosphere_api.governance.decide.locate import AgentLocator
from neurosphere_api.governance.decide.models import (
    AGENT_NOT_REGISTERED,
    SUBJECT_NOT_PERMITTED,
    AgentFacts,
    DecideCounters,
    DecideStatusView,
)
from neurosphere_api.governance.decide.redact import out_of_scope_codes, redact_response
from neurosphere_api.governance.decide.scope import decision_scope_for
from neurosphere_api.ingest.auth import ProducerRegistration

__all__ = [
    "DECISION_POINT",
    "DECISION_POINT_UNSUPPORTED",
    "DecideService",
    "not_permitted",
    "parse_request",
]

#: The one enforcement point this route answers for.
DECISION_POINT: Final = "sdk"
DECISION_POINT_UNSUPPORTED: Final = "decision_point_unsupported"
INVALID_DECISION_REQUEST: Final = "invalid_decision_request"
_SCHEMA_VERSION: Final = "1.2.0"
_EMPTY_DIGEST: Final = "sha256:" + hashlib.sha256(b"[]").hexdigest()
_MAX_DETAIL: Final = 128
_SAFE_REF: Final = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")
_NOT_PERMITTED_DETAIL: Final = "The agent is not one this producer may ask about."

_log = logging.getLogger("neurosphere_api.governance.decide")


def not_permitted() -> ForbiddenError:
    """The one 403 every not-permitted case answers with (same message, same reason)."""
    return ForbiddenError(_NOT_PERMITTED_DETAIL, reason=SUBJECT_NOT_PERMITTED)


def parse_request(raw: bytes) -> PolicyDecisionRequest:
    """The body as a ``PolicyDecisionRequest``; 422 ``invalid_decision_request`` naming nothing
    from the input (FastAPI's own 422 would echo it)."""
    try:
        document = json.loads(raw)
        return PolicyDecisionRequest.model_validate(document)
    except (ValueError, RecursionError, ValidationError):
        raise InvalidSchemaError(
            "The body is not a PolicyDecisionRequest.", reason=INVALID_DECISION_REQUEST
        ) from None


def _text(value: object) -> str | None:
    """A string from a (possibly nested) contract ``RootModel``, else ``None``."""
    for _ in range(4):
        if not hasattr(value, "root"):
            break
        value = getattr(value, "root")  # noqa: B009
    return value if isinstance(value, str) and value else None


def _safe_ref(request_ref: str | None) -> str:
    if request_ref is None:
        return "none"
    if _SAFE_REF.fullmatch(request_ref) and not GUID.search(request_ref):
        return request_ref
    return "h-" + hashlib.sha256(request_ref.encode("utf-8")).hexdigest()[:16]


def _detail(effect: str, ref: str, rule_ids: Sequence[str]) -> str:
    """``effect=<e>:ref=<r>:rules=<id>=<id>...`` bounded to the audit detail pattern."""
    head = f"effect={effect}:ref={ref}"
    kept: list[str] = []
    for rule_id in rule_ids:
        candidate = head + ":rules=" + "=".join([*kept, rule_id])
        if len(candidate) > _MAX_DETAIL:
            break
        kept.append(rule_id)
    return head + ":rules=" + "=".join(kept) if kept else head


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _uuid4() -> str:
    return str(uuid.uuid4())


class DecideService:
    """The decision API's logic (see the module docstring). One instance per app."""

    def __init__(
        self,
        *,
        decider: PolicyDecider,
        catalog: CatalogRepository,
        locator: AgentLocator,
        settings: EnforcementSettings,
        limiter: DecideRateLimiter,
        audit: AuditRepository | None,
        alerts: FailOpenAlerts,
        counters: DecideCounters,
        clock: Callable[[], datetime] = _utc_now,
        id_factory: Callable[[], str] = _uuid4,
    ) -> None:
        self._decider = decider
        self._catalog = catalog
        self._locator = locator
        self._settings = settings
        self._limiter = limiter
        self._audit = audit
        self._alerts = alerts
        self.counters = counters
        self._clock = clock
        self._ids = id_factory

    # -- settings the route echoes ----------------------------------------------------------

    def failure_mode(self) -> str:
        """The stored ``sdk_failure_mode`` (header ``X-NS-Guard-Failure-Mode``)."""
        return self._settings.failure_mode()

    def status(self, scope: IdentityScope) -> DecideStatusView:
        """Counters of the caller's own cloud and customer (the route checked the permission)."""
        return DecideStatusView(
            rate_limit_per_minute=self._settings.rate_per_minute(),
            sdk_failure_mode=self._settings.failure_mode(),
            producers=self.counters.for_customer(scope.cloud, scope.customer_id),
        )

    # -- the decision -------------------------------------------------------------------------

    async def decide(
        self,
        producer: ProducerRegistration,
        request: PolicyDecisionRequest,
        *,
        correlation_id: str,
        fail_open_report: int = 0,
    ) -> PolicyDecisionResponse:
        now = self._clock()
        stamp = now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        pid, cloud, customer = producer.producer_id, producer.cloud, producer.customer_id
        try:
            self._limiter.acquire(pid)
        except RateLimitedError:
            self.counters.count(pid, cloud, customer, "rate_limited")
            raise
        self.counters.seen(pid, cloud, customer, stamp)
        await self._alerts.report(
            producer, fail_open_report, correlation_id=correlation_id, now=now
        )
        if request.decision_point.root != DECISION_POINT:
            raise InvalidSchemaError(
                "This route answers the sdk decision point only.",
                reason=DECISION_POINT_UNSUPPORTED,
            )
        agent_id = _text(request.agent_id)
        facts = await self._locator.locate(cloud, customer, agent_id) if agent_id else None
        if agent_id is None or not self._permitted(producer, facts):
            if agent_id is not None and self._own_unregistered(producer, agent_id):
                self.counters.count(pid, cloud, customer, "audit")
                return self._unregistered(now)
            self.counters.count(pid, cloud, customer, "not_permitted")
            raise not_permitted()
        assert facts is not None  # narrowed by _permitted
        scope = decision_scope_for(producer, facts)
        narrowed, ignored = await self._narrow(scope, facts, request)
        decision = await self._decider.decide_detail(scope, narrowed, now=now)
        response = redact_response(decision.response, extra_reasons=out_of_scope_codes(ignored))
        self.counters.count(pid, cloud, customer, response.effect)
        if decision.would_deny:
            await self._record(scope, producer, facts, request, decision, correlation_id)
        return response

    @staticmethod
    def _permitted(producer: ProducerRegistration, facts: AgentFacts | None) -> bool:
        return (
            facts is not None
            and facts.cloud == producer.cloud
            and facts.customer_id == producer.customer_id
            and facts.lifecycle_status != "retired"
            and facts.source_id in producer.allowed_source_ids
        )

    @staticmethod
    def _own_unregistered(producer: ProducerRegistration, agent_id: str) -> bool:
        """The id has the shape the SDK derives for an agent of one of the producer's sources
        (``<cloud>:<customer>:<source slug>:agent:<id>``)."""
        parts = agent_id.split(":", 4)
        if len(parts) != 5 or parts[3] != "agent":
            return False
        if parts[0] != producer.cloud or parts[1] != producer.customer_id:
            return False
        return parts[2] in {slug(s, "trace") for s in producer.allowed_source_ids}

    def _unregistered(self, now: datetime) -> PolicyDecisionResponse:
        return PolicyDecisionResponse.model_validate(
            {
                "schema_version": _SCHEMA_VERSION,
                "decision_id": self._ids(),
                "decided_at": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "effect": "audit",
                "mode": "audit",
                "matches": [],
                "reason_codes": [AGENT_NOT_REGISTERED],
                "cache_ttl_seconds": self._decider.ttl_seconds(),
                "policy_set_digest": _EMPTY_DIGEST,
                "degraded": False,
            }
        )

    async def _in_domain(self, scope: IdentityScope, entity_id: str, domain: str) -> Any:
        """The entity when the decision scope finds it in ``domain``, else ``None``."""
        try:
            entity = await self._catalog.get_entity(scope, entity_id)
        except Exception as exc:  # an unreadable subject is ignored, never matched
            _log.warning("governance_decide_subject_unreadable reason=%s", type(exc).__name__)
            return None
        if entity is None or _text(getattr(entity, "domain_id", None)) != domain:
            return None
        return entity

    async def _narrow(
        self, scope: IdentityScope, facts: AgentFacts, request: PolicyDecisionRequest
    ) -> tuple[PolicyDecisionRequest, int]:
        """The request with subjects outside the agent's domain removed, and how many were."""
        body = request.model_dump(mode="json")
        domain = facts.domain_id
        ignored = 0
        version_id = _text(request.agent_version_id)
        if version_id is not None:
            version = await self._in_domain(scope, version_id, domain)
            if not isinstance(version, AgentVersion) or _text(version.agent_id) != facts.agent_id:
                body["agent_version_id"] = None
                ignored += 1
        for key in ("tool_id", "mcp_server_id"):
            value = _text(getattr(request, key))
            if value is not None and await self._in_domain(scope, value, domain) is None:
                body[key] = None
                ignored += 1
        model = body.get("model")
        deployment = model.get("deployment_id") if isinstance(model, dict) else None
        if isinstance(model, dict) and isinstance(deployment, str):
            if await self._in_domain(scope, deployment, domain) is None:
                model["deployment_id"] = None
                ignored += 1
        kept: list[str] = []
        for asset in body.get("data_asset_ids") or []:
            if await self._in_domain(scope, asset, domain) is not None:
                kept.append(asset)
            else:
                ignored += 1
        body["data_asset_ids"] = kept
        return PolicyDecisionRequest.model_validate(body), ignored

    async def _record(
        self,
        scope: IdentityScope,
        producer: ProducerRegistration,
        facts: AgentFacts,
        request: PolicyDecisionRequest,
        decision: PolicyDecision,
        correlation_id: str,
    ) -> None:
        """One ``govpolicy.decide`` record: producer (actor), agent (subject), rule ids, request
        ref and correlation id. Never the request's model or asset ids."""
        if self._audit is None:
            return
        response = decision.response
        request_ref = _text(request.request_ref)
        rule_ids = [m.rule_id.root for m in response.matches]
        subject = make_subject(
            facts.agent_id,
            "agent",
            state={
                "decision_id": response.decision_id.root,
                "producer_id": producer.producer_id,
                "effect": response.effect,
                "mode": response.mode.root,
                "decision_point": request.decision_point.root,
                "operation": request.operation,
                "matches": [
                    [m.policy_id.root, m.policy_version, m.rule_id.root, m.effect]
                    for m in response.matches
                ],
                "applied_exception_ids": list(decision.applied_exception_ids),
                "request_ref": request_ref,
                "policy_set_digest": response.policy_set_digest,
            },
        )
        ctx = AuditContext.from_scope(
            scope, correlation_id=correlation_id, operation=OPERATION_DECIDE, channel="rest"
        )
        effect = "deny" if response.effect == "deny" else "audit_would_deny"
        try:
            await self._audit.append(
                governance_policy_chain_id(producer.customer_id),
                build_after(
                    ctx,
                    subject,
                    result="succeeded",
                    verified=False,
                    detail=_detail(effect, _safe_ref(request_ref), rule_ids),
                ),
            )
        except Exception as exc:  # the answer never depends on the audit write (PRP-105)
            self.counters.audit_failures += 1
            _log.warning("governance_decide_audit_failed reason=%s", type(exc).__name__)
