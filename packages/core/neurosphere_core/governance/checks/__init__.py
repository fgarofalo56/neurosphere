"""Registration check for CI/CD pipelines (PRP-129).

A pipeline asks whether an agent version is registered, approved, free of open policy
violations, risk-assessed and safety-evaluated. :class:`RegistrationChecker` reads through the
read-only ports in :mod:`.ports` and answers with a PRP-110 ``RegistrationCheckResponse``. It
never writes, approves, activates, suspends or waives anything, and nothing outside this package
and its API route reads a check result (none is stored).
"""

from __future__ import annotations

from neurosphere_core.governance.checks.engine import (
    RESPONSE_SCHEMA_VERSION,
    CheckReport,
    RegistrationChecker,
    check_domains,
)
from neurosphere_core.governance.checks.models import (
    CHECK_NAMES,
    DEFAULT_FAIL_ON,
    REASON_CODES,
    SEVERITY_RANK,
    CheckName,
    CheckOutcome,
    CheckSettings,
    CheckStatus,
    Decision,
    decide,
)
from neurosphere_core.governance.checks.ports import (
    ApprovalReader,
    ApprovalRequirement,
    CatalogReader,
    PlaneUnavailableError,
    RiskReader,
    RiskSystem,
    SafetyReader,
    VersionList,
    ViolationList,
    ViolationReader,
)

__all__ = [
    "CHECK_NAMES",
    "DEFAULT_FAIL_ON",
    "REASON_CODES",
    "RESPONSE_SCHEMA_VERSION",
    "SEVERITY_RANK",
    "ApprovalReader",
    "ApprovalRequirement",
    "CatalogReader",
    "CheckName",
    "CheckOutcome",
    "CheckReport",
    "CheckSettings",
    "CheckStatus",
    "Decision",
    "PlaneUnavailableError",
    "RegistrationChecker",
    "RiskReader",
    "RiskSystem",
    "SafetyReader",
    "VersionList",
    "ViolationList",
    "ViolationReader",
    "check_domains",
    "decide",
]
