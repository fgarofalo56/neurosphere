"""Registration prerequisites evaluated by the published PRP-105 decider."""

import json
from dataclasses import dataclass
from datetime import datetime

from neurosphere_contracts.actions.v1.action_intent import PrerequisiteResult
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_contracts.policy.v1.policy_decision_request import PolicyDecisionRequest

from neurosphere_core.actions.models import format_timestamp
from neurosphere_core.governance.policy import PolicyDecider
from neurosphere_core.scope import IdentityScope


@dataclass(frozen=True, slots=True)
class RegistrationResult:
    results: tuple[PrerequisiteResult, ...]
    mode: str
    blocked: bool
    policy_id: str | None = None
    policy_version: int | None = None


class RegistrationCheck:
    """Read-only check. Audit findings are warnings, never failed activation checks."""

    def __init__(self, decider: PolicyDecider) -> None:
        self._decider = decider

    async def run(
        self, scope: IdentityScope, entity: AgentVersion, *, now: datetime
    ) -> RegistrationResult:
        # Registration is an explicit governance request, not a cached telemetry query.
        self._decider.invalidate(scope.customer_id)
        decision = await self._decider.decide_detail(
            scope,
            PolicyDecisionRequest.model_validate(
                {
                    "schema_version": "1.2.0",
                    "decision_point": "registration",
                    "operation": "register",
                    "agent_version_id": entity.id,
                    "agent_id": entity.agent_id,
                }
            ),
            now=now,
        )
        response = decision.response
        mode = response.mode.root
        matches = response.matches
        results = []
        for kind in ("registration_required", "required_owner", "required_approval"):
            selected = [m for m in matches if m.rule_kind.root == kind]
            failed = any(m.effect == "deny" for m in selected)
            warning = any(m.effect == "audit" for m in selected)
            results.append(
                PrerequisiteResult.model_validate(
                    {
                        "check_id": "registration_" + kind,
                        "status": "failed" if failed else "warning" if warning else "passed",
                        "detail": json.dumps(
                            {
                                "mode": mode,
                                "matches": [
                                    {
                                        "policy_id": m.policy_id.root,
                                        "policy_version": m.policy_version,
                                        "rule_id": m.rule_id.root,
                                        "effect": m.effect,
                                        "mode": next(
                                            (
                                                b.mode
                                                for b in decision.bindings
                                                if b.policy_id == m.policy_id.root
                                                and b.rule_id == m.rule_id.root
                                            ),
                                            mode,
                                        ),
                                    }
                                    for m in selected
                                ],
                            },
                            separators=(",", ":"),
                        )[:1024],
                        "evaluated_at": format_timestamp(now),
                        "evidence_ids": [],
                    }
                )
            )
        if response.degraded or any(
            str(getattr(r, "root", r))
            in ("snapshot_unavailable", "catalog_unavailable", "matches_truncated")
            for r in response.reason_codes
        ):
            results.append(
                PrerequisiteResult.model_validate(
                    {
                        "check_id": "registration_snapshot",
                        "status": "unknown",
                        "detail": "registration decision unavailable or incomplete",
                        "evaluated_at": format_timestamp(now),
                        "evidence_ids": [],
                    }
                )
            )
        policy = next((m for m in matches if m.rule_kind.root == "required_approval"), None)
        return RegistrationResult(
            tuple(results),
            mode,
            response.effect == "deny",
            None if policy is None else policy.policy_id.root,
            None if policy is None else policy.policy_version,
        )
