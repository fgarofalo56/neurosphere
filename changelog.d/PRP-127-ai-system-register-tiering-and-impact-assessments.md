### Added
- AI system register under `/api/v1/risk` and the console page "AI system register" (Governance): group catalog agents, agent versions and model deployments into a system, record a risk tier with questionnaire answers (shown only as "Recorded as <tier> by <person> on <date>"), and write impact assessments that a second person reviews through HITL (PRP-127).
- Permissions `risk.read` (viewer, analyst, steward, admin, security auditor) and `risk.manage` (steward, admin) (PRP-127).
- Optional component `risk_register` with `NS_RISK_REGISTER_ENABLED` and `NS_RISK_REGISTER_BACKEND` (PRP-127).
- Cosmos containers `ai_systems`, `risk_determinations`, `impact_assessments`, `alert_rules`, `incidents`, `attestations` and `attestation_campaigns`, and PostgreSQL migration 0003 (PRP-127).
