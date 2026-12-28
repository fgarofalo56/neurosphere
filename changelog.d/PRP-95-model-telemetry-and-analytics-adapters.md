### Added
- `openai_compatible`, `bedrock` and `vertex` copilot model adapters for `NS_PLATFORM` `aws`, `gcp` and `kubernetes`, with exact approved endpoint hosts in `NS_COPILOT_APPROVED_HOSTS`. All three are disabled with `not_verified` until the capability matrix has a row for the model (PRP-95).
- `NS_TELEMETRY_EXPORTER=otlp` exports spans and metrics over OTLP/HTTP, with reference Collector configurations for AWS, GCP and on-prem in `infra/observability/collector/` (PRP-95).
- A PostgreSQL analytics adapter (`NS_ANALYTICS_BACKEND=postgres`). Its connection pool is not wired yet, so the component reports `analytics_executor_unavailable` (PRP-95).

### Changed
- Off Azure, the `approved_endpoint` and `foundry_agent` copilot modes are now refused with `platform_not_supported` (PRP-95).
- `create_databricks_executor` accepts a token provider; without one it uses the Azure credential as before (PRP-95).
