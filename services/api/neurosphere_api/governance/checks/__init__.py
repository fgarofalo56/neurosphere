"""CI/CD registration check API (PRP-129).

``POST /api/v1/governance/checks/registration`` lets a CI principal holding
``registration.check`` ask whether an agent version is registered, approved and in good standing.
It reads and reports; it never approves, activates, suspends or waives anything. The engine is
:mod:`neurosphere_core.governance.checks`; this package adds the route, the per-principal rate
limit, the body limits, the audit record and the plane adapters.
"""

from neurosphere_api.governance.checks.plane import (
    STATE_ATTRIBUTE,
    GovCheckPlane,
    GovCheckRateLimiter,
    configure_governance_checks,
    get_plane,
    principal_key,
)

__all__ = [
    "STATE_ATTRIBUTE",
    "GovCheckPlane",
    "GovCheckRateLimiter",
    "configure_governance_checks",
    "get_plane",
    "principal_key",
]
