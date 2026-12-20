### Added
- Route `POST /api/v1/governance/checks/registration` (`registration.check`): a CI pipeline asks whether an agent version is registered, approved, free of open policy violations, risk-assessed and safety-evaluated, and gets one status and reason code per check plus the PRP-110 result and exit code. It reads and writes one `governance.registration_check` audit record; it approves nothing (PRP-129).
- Permission `registration.check`, held by viewer, analyst, domain steward and admin (GD-45) (PRP-129).
- Optional component `governance_checks` with `NS_GOV_CHECK_ENABLED`, `NS_GOV_CHECK_FAIL_ON`, `NS_GOV_CHECK_MIN_SEVERITY`, `NS_GOV_CHECK_RATE_PER_MINUTE`, `NS_GOV_CHECK_BURST` and `NS_RISK_ASSESSMENT_REQUIRED_TIERS` (PRP-129).
- GitHub composite Action `integrations/github-action/` (stdlib client, GitHub OIDC to Entra federated credential, exit codes 0/1/2, every error is 2) with a sample workflow (PRP-129).
- Docs `docs/integrations/cicd.md` (API, exit codes, operator steps, Azure DevOps and Jenkins `curl` recipes) and `docs/integrations/cicd-verification.md` (PRP-129).
