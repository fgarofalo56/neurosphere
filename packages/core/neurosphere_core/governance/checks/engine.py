"""The registration check engine (PRP-129 item 2).

:class:`RegistrationChecker` answers a CI pipeline's ``RegistrationCheckRequest`` with a
``RegistrationCheckResponse``: one entry per check, the PRP-110 result and exit code. It reads
through the ports in :mod:`.ports` and never writes, approves, activates or waives anything: a
green answer is evidence of recorded state at ``decided_at``, not an approval.

No-oracle rule. The subject is looked up exactly once with the caller's scope and is only used
when it lies in a domain where the caller holds ``registration.check`` (and the read-class
``allowed_domains``). A missing id, an id in another domain, customer or cloud, and an id outside
the caller's permitted domains all take that same single lookup and return the same constant
answer (``registered: fail`` / ``not_registered``, every other check ``not_applicable`` /
``not_registered``). ``evidence_ref`` is set only where the caller also holds ``data.read``.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_contracts.policy.v1.registration_check_request import (
    RegistrationCheckRequest,
    RegistrationCheckRequest1,
    RegistrationCheckRequest2,
)
from neurosphere_contracts.policy.v1.registration_check_response import RegistrationCheckResponse

from neurosphere_core.auth.scope.permissions import Permission, domains_with_permission, permits
from neurosphere_core.governance.checks.models import (
    CHECK_NAMES,
    SEVERITY_RANK,
    CheckName,
    CheckOutcome,
    CheckSettings,
    Decision,
    decide,
)
from neurosphere_core.governance.checks.ports import (
    ApprovalReader,
    CatalogReader,
    PlaneUnavailableError,
    RiskReader,
    SafetyReader,
    ViolationReader,
)
from neurosphere_core.scope import IdentityScope

__all__ = [
    "RESPONSE_SCHEMA_VERSION",
    "CheckReport",
    "RegistrationChecker",
    "check_domains",
]

RESPONSE_SCHEMA_VERSION: Final = "1.0.0"
_UNAVAILABLE: Final[dict[CheckName, str]] = {
    "registered": "catalog_unavailable",
    "approved": "policy_plane_unavailable",
    "policy_clean": "policy_plane_unavailable",
    "risk_assessed": "risk_register_unavailable",
    "safety_evaluated": "safety_records_unavailable",
}


def _text(value: object) -> str | None:
    """A string from a (possibly nested) contract ``RootModel``, else ``None``."""
    for _ in range(4):
        if not hasattr(value, "root"):
            break
        value = getattr(value, "root")  # noqa: B009
    return value if isinstance(value, str) and value else None


def _timestamp(now: datetime) -> str:
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _new_check_id() -> str:
    return "chk-" + uuid.uuid4().hex


def check_domains(scope: IdentityScope, *, now: datetime) -> frozenset[str]:
    """Domains where ``scope`` may run the check: ``registration.check`` held through an
    unexpired role, limited to the scope's allowed domains in its own cloud and customer."""
    prefix = f"{scope.cloud}:{scope.customer_id}:"
    held = domains_with_permission(scope, Permission.REGISTRATION_CHECK, now=now)
    allowed = set(scope.allowed_domains)
    return frozenset(d for d in held if d in allowed and d.startswith(prefix))


@dataclass(frozen=True, slots=True)
class CheckReport:
    """The response plus what the audit record may name: the subject the caller can see (its
    canonical id and domain), or ``None`` for both when nothing visible was found."""

    response: RegistrationCheckResponse
    subject_id: str | None
    domain_id: str | None
    decision: Decision


def _not_registered(check: CheckName) -> CheckOutcome:
    if check == "registered":
        return CheckOutcome("registered", "fail", "not_registered")
    return CheckOutcome(check, "not_applicable", "not_registered")


class RegistrationChecker:
    """Read-only answer to a registration check. Holds no state between calls."""

    def __init__(
        self,
        catalog: CatalogReader,
        *,
        settings: CheckSettings | None = None,
        approvals: ApprovalReader | None = None,
        violations: ViolationReader | None = None,
        risk: RiskReader | None = None,
        safety: SafetyReader | None = None,
        id_factory: Callable[[], str] = _new_check_id,
    ) -> None:
        self._catalog = catalog
        self.settings = settings or CheckSettings()
        self._approvals = approvals
        self._violations = violations
        self._risk = risk
        self._safety = safety
        self._new_id = id_factory

    async def check(
        self, scope: IdentityScope, request: RegistrationCheckRequest, *, now: datetime
    ) -> RegistrationCheckResponse:
        return (await self.evaluate(scope, request, now=now)).response

    async def evaluate(
        self, scope: IdentityScope, request: RegistrationCheckRequest, *, now: datetime
    ) -> CheckReport:
        body = request.root
        domains = check_domains(scope, now=now)
        subject, domain, outcomes = await self._run(scope, body, domains, now)
        ordered = sorted(outcomes, key=lambda o: CHECK_NAMES.index(o.check))
        decision = decide(ordered, self.settings.fail_on)
        response = RegistrationCheckResponse.model_validate(
            {
                "schema_version": RESPONSE_SCHEMA_VERSION,
                "check_id": self._new_id(),
                "result": decision.result,
                "exit_code": decision.exit_code,
                "checks": [
                    {
                        "check": o.check,
                        "status": o.status,
                        "reason_code": o.reason_code,
                        "evidence_ref": o.evidence_ref,
                    }
                    for o in ordered
                ],
                "decided_at": _timestamp(now),
            }
        )
        return CheckReport(response, subject, domain, decision)

    # -- subject resolution -----------------------------------------------------------------

    async def _run(
        self,
        scope: IdentityScope,
        body: RegistrationCheckRequest1 | RegistrationCheckRequest2,
        domains: frozenset[str],
        now: datetime,
    ) -> tuple[str | None, str | None, list[CheckOutcome]]:
        version_id = _text(body.agent_version_id)
        agent_id = _text(body.agent_id)
        missing = [_not_registered(c) for c in CHECK_NAMES]
        subject_id = version_id or agent_id
        if subject_id is None:
            return None, None, missing
        try:
            entity = await self._catalog.get(scope, subject_id)
        except Exception:
            return None, None, self._all_unknown_registered()
        if entity is None or _text(entity.domain_id) not in domains:
            return None, None, missing
        domain = _text(entity.domain_id) or ""
        if version_id is not None:
            if not isinstance(entity, AgentVersion):
                return None, None, missing
            if agent_id is not None and entity.agent_id != agent_id:
                return None, None, missing
            outcomes = await self._version_checks(scope, entity, body, now)
            return entity.id, domain, outcomes
        if not isinstance(entity, Agent):
            return None, None, missing
        semver = _text(body.semver)
        config_hash = _text(body.config_hash)
        if semver is None and config_hash is None:
            return entity.id, domain, await self._agent_checks(scope, entity)
        return await self._resolve_version(scope, entity, domain, domains, body, now)

    def _all_unknown_registered(self) -> list[CheckOutcome]:
        return [
            CheckOutcome("registered", "unknown", "catalog_unavailable"),
            *(CheckOutcome(c, "not_applicable", "not_registered") for c in CHECK_NAMES[1:]),
        ]

    async def _resolve_version(
        self,
        scope: IdentityScope,
        agent: Agent,
        domain: str,
        domains: frozenset[str],
        body: RegistrationCheckRequest1 | RegistrationCheckRequest2,
        now: datetime,
    ) -> tuple[str | None, str | None, list[CheckOutcome]]:
        """Find the one version of ``agent`` named by ``semver`` (else by ``config_hash``)."""
        semver = _text(body.semver)
        config_hash = _text(body.config_hash)
        rest = [CheckOutcome(c, "not_applicable", "not_registered") for c in CHECK_NAMES[1:]]
        try:
            listed = await self._catalog.versions_of(scope, agent.id, domain)
        except Exception:
            return agent.id, domain, self._all_unknown_registered()
        candidates = [
            v
            for v in listed.items
            if v.agent_id == agent.id
            and _text(v.domain_id) in domains
            and (
                _text(v.semver) == semver
                if semver is not None
                else _text(v.config_hash) == config_hash
            )
        ]
        if len(candidates) > 1:
            first = CheckOutcome("registered", "fail", "ambiguous_version")
            return agent.id, domain, [first, *rest]
        if not candidates:
            if listed.truncated:
                first = CheckOutcome("registered", "unknown", "lookup_truncated")
            else:
                first = CheckOutcome("registered", "fail", "version_not_found")
            return agent.id, domain, [first, *rest]
        version = candidates[0]
        return version.id, domain, await self._version_checks(scope, version, body, now)

    # -- the five checks ---------------------------------------------------------------------

    def _evidence(self, scope: IdentityScope, domain: str, ref: str, now: datetime) -> str | None:
        return ref if permits(scope, Permission.DATA_READ, now=now, domain_id=domain) else None

    async def _guard(
        self, check: CheckName, run: Callable[[], Awaitable[CheckOutcome]]
    ) -> CheckOutcome:
        try:
            return await run()
        except PlaneUnavailableError:
            return CheckOutcome(check, "unknown", _UNAVAILABLE[check])
        except Exception:
            return CheckOutcome(check, "unknown", "check_error")

    async def _version_checks(
        self,
        scope: IdentityScope,
        version: AgentVersion,
        body: RegistrationCheckRequest1 | RegistrationCheckRequest2,
        now: datetime,
    ) -> list[CheckOutcome]:
        domain = _text(version.domain_id) or ""
        subjects = (version.id, version.agent_id)

        async def registered() -> CheckOutcome:
            return self._registered(scope, version, body, now)

        async def approved() -> CheckOutcome:
            return await self._approved(scope, version, now)

        async def policy() -> CheckOutcome:
            return await self._policy_clean(scope, domain, subjects)

        async def risk() -> CheckOutcome:
            return await self._risk_assessed(scope, (version.agent_id, version.id))

        async def safety() -> CheckOutcome:
            if self._safety is None:
                return CheckOutcome("safety_evaluated", "unknown", "safety_records_unavailable")
            if await self._safety.evaluated(scope, version):
                return CheckOutcome("safety_evaluated", "pass", "safety_evaluated")
            return CheckOutcome("safety_evaluated", "fail", "no_safety_evaluation")

        return [
            await self._guard("registered", registered),
            await self._guard("approved", approved),
            await self._guard("policy_clean", policy),
            await self._guard("risk_assessed", risk),
            await self._guard("safety_evaluated", safety),
        ]

    async def _agent_checks(self, scope: IdentityScope, agent: Agent) -> list[CheckOutcome]:
        domain = _text(agent.domain_id) or ""
        lifecycle = _text(agent.lifecycle_status)

        async def policy() -> CheckOutcome:
            return await self._policy_clean(scope, domain, (agent.id,))

        async def risk() -> CheckOutcome:
            return await self._risk_assessed(scope, (agent.id,))

        if lifecycle in ("deprecated", "retired"):
            first = CheckOutcome("registered", "fail", f"agent_{lifecycle}")
        else:
            first = CheckOutcome("registered", "pass", "registered")
        return [
            first,
            CheckOutcome("approved", "unknown", "version_not_specified"),
            await self._guard("policy_clean", policy),
            await self._guard("risk_assessed", risk),
            CheckOutcome("safety_evaluated", "unknown", "safety_records_unavailable"),
        ]

    def _registered(
        self,
        scope: IdentityScope,
        version: AgentVersion,
        body: RegistrationCheckRequest1 | RegistrationCheckRequest2,
        now: datetime,
    ) -> CheckOutcome:
        lifecycle = _text(version.lifecycle_status)
        if lifecycle in ("deprecated", "retired"):
            return CheckOutcome("registered", "fail", f"version_{lifecycle}")
        semver = _text(body.semver)
        if semver is not None and _text(version.semver) != semver:
            return CheckOutcome("registered", "fail", "semver_mismatch")
        config_hash = _text(body.config_hash)
        if config_hash is not None and _text(version.config_hash) != config_hash:
            return CheckOutcome("registered", "fail", "config_hash_mismatch")
        domain = _text(version.domain_id) or ""
        return CheckOutcome(
            "registered", "pass", "registered", self._evidence(scope, domain, version.id, now)
        )

    async def _approved(
        self, scope: IdentityScope, version: AgentVersion, now: datetime
    ) -> CheckOutcome:
        state = _text(version.approval.state) if version.approval is not None else None
        domain = _text(version.domain_id) or ""
        if state == "approved":
            return CheckOutcome(
                "approved", "pass", "approved", self._evidence(scope, domain, version.id, now)
            )
        if state in ("pending", "rejected", "suspended"):
            return CheckOutcome("approved", "fail", f"approval_{state}")
        if self._approvals is None:
            raise PlaneUnavailableError
        requirement = await self._approvals.approval_requirement(scope, version, now=now)
        if requirement == "required":
            return CheckOutcome("approved", "fail", "approval_required")
        if requirement == "not_required":
            return CheckOutcome("approved", "not_applicable", "approval_not_required")
        return CheckOutcome("approved", "unknown", "approval_rule_unavailable")

    async def _policy_clean(
        self, scope: IdentityScope, domain: str, subjects: tuple[str, ...]
    ) -> CheckOutcome:
        if self._violations is None:
            raise PlaneUnavailableError
        found = await self._violations.open_violations(scope, domain, subjects)
        floor = SEVERITY_RANK[self.settings.min_severity]
        if any(SEVERITY_RANK.get(s, SEVERITY_RANK["critical"]) >= floor for s in found.severities):
            return CheckOutcome("policy_clean", "fail", "open_violations")
        if found.truncated:
            return CheckOutcome("policy_clean", "unknown", "violations_truncated")
        return CheckOutcome("policy_clean", "pass", "no_open_violations")

    async def _risk_assessed(self, scope: IdentityScope, members: tuple[str, ...]) -> CheckOutcome:
        if self._risk is None:
            raise PlaneUnavailableError
        found = await self._risk.systems_containing(scope, members)
        systems = [s for s in found if s.state == "registered"]
        if not systems:
            return CheckOutcome("risk_assessed", "fail", "no_ai_system")
        required = self.settings.required_assessment_tiers
        for system in sorted(systems, key=lambda s: (s.domain_id, s.ai_system_id)):
            tier = await self._risk.latest_tier(scope, system.domain_id, system.ai_system_id)
            if tier is None:
                return CheckOutcome("risk_assessed", "fail", "no_risk_determination")
            if tier in required and not await self._risk.assessment_approved(
                scope, system.domain_id, system.ai_system_id
            ):
                return CheckOutcome("risk_assessed", "fail", "assessment_not_approved")
        return CheckOutcome("risk_assessed", "pass", "risk_recorded")
