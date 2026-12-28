### Added
- Secret readers for AWS Secrets Manager, Google Secret Manager, mounted Kubernetes Secrets and Vault or OpenBao KV on `NS_PLATFORM` `aws`, `gcp` and `kubernetes`, each limited to an allowlist (PRP-94).
- Sign-in without a stored credential: EKS roles, GKE service accounts, RDS and Cloud SQL IAM for PostgreSQL, MSK and Google Managed Kafka, S3, Google Cloud Storage, Bedrock and Vertex. None has run against a real account (PRP-94).
- `NS_WORKER_IDENTITY_AUDIENCE`: the workers prove their Entra identity with a validated managed-identity token. Off by default (PRP-94, #131).
- PostgreSQL analytics uses the platform's own database connection, and Databricks analytics off Azure takes a token from a secret store (PRP-94).

### Changed
- Off Azure the API and the workers read the pseudonym key from the platform's secret store. `NS_AUTH_PSEUDONYM_KEY` is refused there outside `NS_ENV=local` (PRP-94).
- The connector list returns `credential_kinds`, and the credential field offers only the kinds the deployment can read (PRP-94).
- Outside `NS_ENV=local` a password, key or connection string in a PostgreSQL, Kafka, object-store or secret-store setting is refused with `static_credential_refused` (PRP-94).
- Off Azure, content capture reports `capture_key_wrap_unavailable` (PRP-94).
