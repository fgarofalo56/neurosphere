### Added
- Agent and model cards under `/api/v1/cards` and the console page "Agent and model cards" (Governance): one row per field, each with its source (catalog, evaluation result, evaluation record, policy engine, AI system register) or "not recorded", an export hash, and JSON and Markdown export that needs `data.export` and writes one `card.export` audit record (PRP-131).
- Evaluation records under `/api/v1/evaluation/safety`: a steward records the result of a run made with their own tooling (method, time, counts per severity or unknown, pass flag or unknown, evidence pointers, dataset) or derives a record from a stored evaluation result. No text field exists; evidence is pointers only (PRP-131).
- `SafetyEvaluationReader.latest_for(scope, subject_id)` in `neurosphere_core.evaluation.safety` for the CI check and the approval flow to read (PRP-131).
- Optional components `safety_evaluations` and `cards` with `NS_CARDS_ENABLED` and `NS_CARDS_BACKEND` (PRP-131).
- Cosmos containers `safety_evaluation_records` and `product_usage` (declared for PRP-134), and PostgreSQL migration 0004 (PRP-131).
