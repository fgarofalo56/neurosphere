# ADR-0010: Multi-cloud hosting

- Status: Accepted (D-1 to D-12 decided; D-13 open until PRP-85 item 6)
- Date: 2026-12-09
- Deciders: Frank Garofalo (owner); decisions of 2026-11-16, Clarification 5 confirmed 2026-12-09
- Relates to: PRP-85 to PRP-98, `docs/adr/0002-stack-pins.md`, `docs/adr/0004-contract-versioning.md`, original PRD section 5f (`git show 9fbf5f4c:docs/PRD.md`, restored by owner decision of 2026-11-16)

## Context

The original PRD (section 5f) asked for a platform deployable to Azure, AWS, GCP or on-prem Kubernetes, with provider-specific managed-service substitutions behind a common abstraction layer, reference IaC per target, cloud-agnostic core logic and a documented RPO and RTO per target. The v1.2 documents excluded AWS, GCP and on-prem hosting. On 2026-11-16 the owner restored all four targets. This ADR records the architecture decisions the program PRP-85 to PRP-98 builds on. PRP-85 lays the foundation without changing any Azure behaviour; PRP-86 to PRP-98 fill in the contract revision, adapters, Helm, Terraform and conformance.

What the code looks like today: composition is Cosmos-by-construction (the builders instantiate Cosmos classes directly, there is no backend selector); the cloud enum has two members and is also the first segment of every canonical ID; non-test product code has 146 `azure` import lines in 66 files, 36 of them outside adapter-named modules; several ports (event consume, object store, secret reader, token source) have no neutral Protocol. The Cosmos change feed is not used anywhere, which removes the hardest Cosmos-specific dependency.

The program numbering used here is PRP-85 (foundation) to PRP-98 (conformance, gates and the threat-model delta).

## Options

Hosting axis:

1. A new `DeploymentTarget` axis selected by `NS_PLATFORM`, beside the existing `NS_CLOUD` boundary class.
2. Widen the cloud enum to `commercial|government|aws|gcp|onprem`.

Backend strategy:

1. A native service adapter per cloud per port (DynamoDB, Firestore, Pub/Sub, Kinesis and so on).
2. One portable backend set that runs on each cloud's managed service or in-cluster, plus thin per-cloud substitutions for identity, secrets and model endpoints.

## Criteria

Change to the contract surface (259 schema files and every stored canonical ID); preservation of the Government isolation guards; number of adapters to build and conformance-test inside 14 PRPs; air-gap capability; licence gate result; honesty of the labels the product shows.

## Decision

### D-1 Hosting axis

Add `DeploymentTarget` (`azure`, `aws`, `gcp`, `kubernetes`) selected by `NS_PLATFORM`, default `azure`, beside `NS_CLOUD`, which keeps its meaning as the data-boundary class. `government` is valid only with `NS_PLATFORM=azure`; every other combination is refused at settings load (and later in Helm, PRP-96). Canonical IDs are unchanged. Consequence stated plainly: on AWS, GCP and on-prem Kubernetes the canonical ID first segment is `commercial:`. That segment is a boundary label, not a hosting claim, and the docs must say so. The rejected alternative (widening the enum) would be a breaking contract revision across every schema, every regex site and the TypeScript types, for no user-visible gain.

### D-2 One portable backend set

One portable set, not a native adapter per cloud: PostgreSQL, the Kafka API, the S3 API plus a native GCS adapter, generic OIDC, OTLP, and OpenAI-compatible, Bedrock and Vertex model adapters. There are no DynamoDB, Firestore or Pub/Sub adapters. Managed PostgreSQL, managed Kafka and managed object storage on each cloud are provider-specific managed services behind the common ports, which meets the original 5f criteria without the original diagram's technology list. Pub/Sub, OpenSearch, Neo4j, ClickHouse and Qdrant are recorded OPEN.

### Outcomes of D-3 to D-13

| Id | Outcome (decided 2026-11-16 unless stated) | Affects |
|---|---|---|
| D-3 | Principal ids of non-Entra users keep the literal `entra` segment as a namespace label; OIDC principals are minted under it from a hash of tenant label and subject | PRP-86, PRP-93 |
| D-4 | Hyphenated AWS and GCP region names: loosen the `region` pattern as a reviewed `ALLOWED_TIGHTENINGS` entry recorded in ADR-0004 | PRP-86, PRP-97, PRP-98 |
| D-5 | On-prem object store reference: MinIO (customer-run, never linked) only if PRP-92 item 1 verifies a maintained official image and atomic `If-None-Match: *`; otherwise SeaweedFS. Adapter code does not depend on the choice | PRP-87, PRP-92, PRP-96, PRP-98 |
| D-6 | Exactly one identity provider per deployment (`NS_AUTH_PROVIDER=entra|oidc`); generic OIDC refused when `NS_CLOUD=government`; multi-issuer is a follow-up | PRP-93, PRP-96 |
| D-7 | PostgreSQL security stores: audit records as exact bytes (`json`, not `jsonb`) with an UPDATE/DELETE-refusing trigger; tenant isolation by mandatory partition arguments in `PgCollection`; row-level security is a later follow-up | PRP-89, PRP-90, PRP-91 |
| D-8 | A Vault/OpenBao KV secret reader is in scope beside the AWS, GCP and Kubernetes-file readers; it can be cut to a follow-up without affecting the others | PRP-94, PRP-96, PRP-98 |
| D-9 | `aiobotocore` for the AWS adapters, co-resolved with PRP-62's `boto3` in PRP-87 item 1; if they cannot co-resolve, stop and ask | PRP-87, PRP-92, PRP-94, PRP-95, PRP-62 |
| D-10 | One container image set for all platforms; the platform is chosen at run time by `NS_PLATFORM` (cost below) | PRP-87, PRP-96 |
| D-11 | When PRP-98 makes the boundary strict, a named exception is allowed, each with an owning PRP and a follow-up issue; PRP-98 never edits product code | PRP-98 and every PRP with a `KNOWN_LEAKS` entry |
| D-12 | If PRP-95 overruns its session, cut the Vertex adapter first (recorded OPEN); any further cut is the owner's call at that point | PRP-95, PRP-96, PRP-98 |
| D-13 | OPEN, not decided: the owner approves the exact `CLAUDE.md` and `AGENTS.md` diff in the PRP-85 session (item 6) before those two files change | PRP-85 |

Clarification 5 (confirmed by the owner 2026-12-09): non-Azure adapters register through the entry-point group `neurosphere.backends`, one entry point per adapter package declared by PRP-87, so the W36 PRPs never share a registration file. Azure registers explicitly from its composition roots.

If the owner later reverses a decided entry, the affected PRPs are re-planned.

### Per-port mapping

| Port | Portable backend (any Kubernetes, air-gap capable) | AWS | GCP | On-prem Kubernetes |
|---|---|---|---|---|
| Documents, adjacency, outbox, checkpoints, TTL | PostgreSQL, one table per registered container, partition key paths as columns, `doc` as jsonb, `etag`, `expires_at`; outbox polled with `FOR UPDATE SKIP LOCKED`; TTL by read-time filter plus a sweeper tick | RDS for PostgreSQL or Aurora PostgreSQL | Cloud SQL for PostgreSQL or AlloyDB | In-cluster PostgreSQL (CloudNativePG operator) or a customer-run server |
| Catalog graph | Same PostgreSQL through `DocBackend`; traversal stays in the engine as bounded `Query` calls | as above | as above | as above |
| Event streaming | Kafka wire protocol; consumer groups replace the blob checkpoint store | Amazon MSK | Google Cloud Managed Service for Apache Kafka | Apache Kafka through Strimzi |
| Object storage | S3 API through `aiobotocore` | Amazon S3 | Native GCS adapter (`google-cloud-storage`) | MinIO or any S3-compatible store (D-5) |
| Search | PostgreSQL full-text (`tsvector`, `pg_trgm`), scope predicate in the `WHERE` clause before ranking | same (RDS) | same (Cloud SQL) | same |
| Identity | Generic OIDC: exact issuer, JWKS URI, RS256, explicit audiences, declared claim map; Entra stays a first-class strict profile | Cognito user pool or the customer's IdP | Customer's OIDC IdP or Keycloak on GKE; no Google-native IdP is promised | Keycloak |
| Workload identity | A neutral `TokenProvider`; no static key in configuration | IAM roles for service accounts or EKS Pod Identity; RDS IAM tokens; MSK IAM | GKE Workload Identity; Cloud SQL IAM database authentication | Secret-reader port (mounted secret or Vault API); mTLS optional |
| Secret references | Reader set behind `SecretReader`: Kubernetes secret file; Vault/OpenBao KV HTTP API (D-8) | AWS Secrets Manager | Google Secret Manager | Kubernetes secret file or Vault API |
| Model endpoint | `openai_compatible` adapter against any in-cluster or customer endpoint | `bedrock` adapter | `vertex` adapter | `openai_compatible` against an operator-provided server |
| Telemetry export | OTLP to an OpenTelemetry Collector | Collector exporters for CloudWatch or X-Ray | Collector exporter for Google Cloud | Collector to the customer's stack |
| SIEM sink | `kafka` sink beside `stdout`, `file`, `none` | MSK topic | Managed Kafka topic | Kafka topic |
| Analytics | PostgreSQL `Dialect` for the existing SQL adapter base; `fixture` and `none` remain | PostgreSQL dialect; Databricks after the executor takes a neutral token provider | same; Databricks on GCP | PostgreSQL dialect |
| Deployment unit | The Helm 4 chart | EKS | GKE | Any conformant Kubernetes |

Model hosts are approved by exact-match operator configuration per deployment (`NS_COPILOT_APPROVED_HOSTS`) instead of the Azure suffix table; the Government rule is unchanged. Fabric and Synapse stay Azure-only.

### Portable-backend licence notes

- PostgreSQL driver is `asyncpg` (Apache-2.0), not `psycopg` 3, which is LGPL-3.0 and fails the licence gate in `scripts/licenses_report.py`.
- Reference IaC is written as HCL that OpenTofu (MPL-2.0) validates; Terraform has been BUSL-1.1 since 1.6, so OpenTofu is the tool the CI uses. The AWS and Google providers are MPL-2.0.
- Other new packages are Apache-2.0: `aiokafka`, `aiobotocore` (with `botocore`), `google-cloud-storage`, `google-auth`, `opentelemetry-exporter-otlp-proto-http`; `oidc-client-ts` (npm) for the frontend. Transitive licences of `aiobotocore` and the Google libraries are run through the licence script before PRP-87 commits to them. Exact versions are pinned in ADR-0002 at that point and are not stated here.
- Owner note, MinIO: the MinIO server is AGPL-3.0. It is a customer-run service reached over the S3 API, never linked into or distributed with NeuroSphere images. Per D-5 it is the on-prem reference only if PRP-92 verifies a maintained official image and atomic conditional create; the fallback is SeaweedFS (Apache-2.0). Redpanda is BSL-licensed and is not the reference broker; Strimzi-managed Apache Kafka is.
- Infrastructure images (PostgreSQL, `apache/kafka`, Keycloak, OpenBao, OpenTelemetry Collector contrib, CloudNativePG and Strimzi charts, `kind`) are not seen by the Python and npm licence gate; they get ADR-0002 infrastructure rows by digest.

### One image set (D-10)

A single image set serves every platform and `NS_PLATFORM` chooses the backends at run time. Cost: Azure SDKs ship in the images used on AWS and GCP and the reverse, the image grows, and the grype and trivy scan surface widens. The alternative (per-platform images built from extras) gives a cleaner supply chain but adds three images to the release pipeline (PRP-63). Azure adapters stay inside `neurosphere-core`; moving about 30 modules out is churn with no user-visible gain. New adapter code lives in new workspace packages under `packages/`, which the five `uv --frozen` Dockerfiles already copy.

### Platform-outputs schema outline

Module `neurosphere_core.platform.outputs` (a `PlatformOutputs` model and `outputs.schema.json`), written once so PRP-96 (Helm values) and PRP-97 (Terraform outputs) run in parallel. It carries names and identifiers only, never values:

| Group | Content |
|---|---|
| `platform` | The deployment target (`azure`, `aws`, `gcp`, `kubernetes`) and the boundary label |
| Endpoints | PostgreSQL host and port, Kafka bootstrap servers, object-store endpoint and region or project, OIDC issuer and JWKS URI |
| Identities | Role ARNs or service-account identifiers per workload (API, workers), as strings |
| Names | Bucket names, topic names, secret entry names |
| Rule | A field that looks like a secret value (`password`, `secret_value`, `connection_string`) is refused by the schema and by a test; Terraform state is sensitive and the reference modules generate no secret (they create empty entries the operator fills) |

### Threat-model delta

On non-Azure platforms the database, the message broker, the object store and the identity provider become trust boundaries that Azure no longer manages: their authentication, network exposure, encryption at rest, backup and patching are the customer's or the cloud provider's, not Azure's. New attack surface also includes the OIDC issuer and JWKS fetch path, the Kafka client authentication, and the secret-reader allowlists. PRP-98 writes this into `docs/security/threat-model.md`; this ADR does not.

### Azure-only features that degrade

Mechanism: the capability matrix gains a `platform` dimension defaulting to `azure` (PRP-86). A feature whose service has no row for the active platform resolves to unavailable and the component is reported disabled with a reason through the existing paths. Nothing is routed to another cloud to fill a gap.

| Feature | On AWS, GCP and on-prem | Reason code (proposed) | Equivalent, not scoped |
|---|---|---|---|
| Deployment scan (Azure Resource Graph) | disabled | `platform_not_supported` | AWS Resource Explorer or Config; Google Cloud Asset Inventory |
| ARM provisioner, deploy apply, Fabric provisioner | disabled | `platform_not_supported` | none proposed |
| APIM gateway management, gateway poll, APIM MCP front | disabled | `platform_not_supported` | Amazon API Gateway; Apigee |
| Foundry write connector, Foundry discovery, `foundry_agent` copilot adapter | disabled | `platform_not_supported` | Bedrock metadata connector (PRP-62, read only) |
| Azure billing export connector, retail price refresh | disabled; uploaded price sheets still work | `platform_not_supported` | AWS Cost and Usage Report; Google Cloud Billing export |
| Fabric and Synapse analytics | disabled | existing matrix reason | PostgreSQL dialect; Databricks where the customer has it |
| Azure AI Search | replaced by PostgreSQL full-text | n/a | OpenSearch (OPEN) |
| Azure Monitor exporter and workbook | replaced by OTLP | n/a | n/a |
| Event Hubs SIEM sink | replaced by the Kafka sink | n/a | n/a |
| Key Vault references | refused with `credential_reference_invalid`; other reader kinds accepted | existing | n/a |
| Government profile | `NS_CLOUD=government` refused unless `NS_PLATFORM=azure` | startup error | AWS GovCloud, Google Assured Workloads (OPEN) |
| App Service profile | Azure only | n/a | none proposed |

A non-Azure deployment observes agents through the vendor-neutral OpenTelemetry ingest path. Cross-cloud control of Azure resources from a non-Azure host is OPEN and must never be offered for Government.

### Platform settings registry

Names and owner PRP only; each is implemented by its owner, not by PRP-85, except `NS_PLATFORM`. No row holds a credential value.

| Setting | Owner PRP |
|---|---|
| `NS_PLATFORM` | PRP-85 |
| `NS_DOCUMENT_STORE_KIND`, `NS_EVENTSTREAM_KIND`, `NS_OBJECTSTORE_KIND` | PRP-88 |
| `NS_POSTGRES_HOST`, `_PORT`, `_DATABASE`, `_USER`, `_SSLMODE`, `_POOL_MAX`, `_STATEMENT_TIMEOUT_MS`, `NS_POSTGRES_AUTH`, `NS_POSTGRES_PASSWORD` | PRP-89 |
| `NS_SEARCH_PROVIDER=postgres` | PRP-91 |
| `NS_KAFKA_BOOTSTRAP_SERVERS`, `_TOPIC`, `_GROUP_ID`, `_SIEM_TOPIC`, `_CLIENT_ID`, `_SECURITY_PROTOCOL`; `NS_OBJECTSTORE_S3_ENDPOINT_URL`, `_S3_REGION`, `_S3_FORCE_PATH_STYLE`, `_GCS_PROJECT`, `_GCS_API_ENDPOINT`; `NS_AUDIT_SIEM_SINK=kafka` | PRP-92 |
| `NS_AUTH_PROVIDER`, `NS_AUTH_OIDC_*` | PRP-93 |
| `NS_SECRETS_AWS_ACCOUNTS`, `_AWS_REGION`, `_GCP_PROJECTS`, `_K8S_MOUNT_ROOTS`, `_VAULT_ADDRESS`, `_VAULT_MOUNT`, `_VAULT_PATH_PREFIX`, `_VAULT_AUTH`, `_VAULT_ROLE`; `NS_WORKLOAD_IDENTITY` | PRP-94 |
| `NS_WORKLOAD_IDENTITY_SUBJECT`, `NS_WORKLOAD_IDENTITY_ISSUER`; `NS_SECRETS_VAULT_AUDIENCE`, `NS_SECRETS_KEY_WRAP_KEY`; `NS_SECRETS_POSTGRES_PASSWORD_REFERENCE`, `NS_SECRETS_MODEL_TOKEN_REFERENCE`, `NS_SECRETS_DATABRICKS_TOKEN_REFERENCE`, `NS_SECRETS_S3_KEY_ID_REFERENCE`, `NS_SECRETS_S3_SECRET_KEY_REFERENCE` (names of secrets, never values); value `kubernetes` of `NS_WORKLOAD_IDENTITY` | PRP-94 |
| `NS_COPILOT_MODE` (new values `openai_compatible`, `bedrock`, `vertex`), `NS_COPILOT_APPROVED_HOSTS`, `NS_TELEMETRY_EXPORTER`, `NS_ANALYTICS_BACKEND=postgres` | PRP-95 |

### OPEN list

1. Every real AWS and GCP run: `apply`, EKS and GKE install, IAM database and broker authentication, Secrets Manager and Secret Manager, Cognito, Bedrock, Vertex, S3 and GCS against the real services.
2. Measured RPO and RTO on any target; multi-region or multi-zone failover beyond the managed services' defaults.
3. A Pub/Sub adapter, an OpenSearch adapter, and ClickHouse, Neo4j and Qdrant from the original diagram.
4. Government-class boundaries outside Azure (AWS GovCloud, Google Assured Workloads).
5. AWS and GCP equivalents of the Azure-only features above; cross-cloud control of Azure resources.
6. Migration of an existing Cosmos deployment to PostgreSQL (new installs only).
7. Performance at the original NFR scale on PostgreSQL.
8. Smaller non-Kubernetes profiles on other clouds; AKS cluster IaC.
9. A Google-native identity provider choice.
10. D-13: the exact `CLAUDE.md` and `AGENTS.md` wording awaits owner approval (PRP-85 item 6).

Facts to verify inside the named PRP before coding: `aiokafka` SASL support for MSK IAM and Google Managed Kafka (PRP-92); conditional create-if-absent on MinIO (PRP-92); Cloud SQL IAM authentication from Python without a proxy sidecar (PRP-94); Vertex request and streaming shape (PRP-95); Secrets Store CSI provider parameters for AWS and GCP (PRP-96); OpenTofu mocked-provider tests and MSK and Managed Kafka Terraform arguments (PRP-97); `kind` smoke runner capacity (PRP-96); exact versions and transitive licences of every new dependency (PRP-87).

## Consequences

- Hosting on Azure, AWS, GCP and on-prem Kubernetes (including an air-gapped, non-classified on-prem install) is in scope. `docs/PRD.md`, `PRP.md`, `docs/ARCHITECTURE.md`, `CLAUDE.md` and `AGENTS.md` are amended by PRP-85 item 6 (the last two only after D-13 approval) so the build authority no longer contradicts it. `NS_PLATFORM` defaults to `azure`, so every existing deployment is unchanged.
- PRP-85 adds no caller of the new ports; PRP-87 and PRP-88 rewire the composition roots. Azure behaviour, goldens and OpenAPI stay byte-identical until then.
- The import-boundary test with a deletion-only `KNOWN_LEAKS` ratchet (PRP-85) keeps new Azure leaks out; PRP-98 makes it strict, with named exceptions per D-11.
- No FedRAMP, ATO or compliance-parity claim is made for any target. Availability, feature maturity and authorization are separate gates. Government stays Azure-only and is never bridged to Commercial or to another platform.
- Every real AWS, GCP and on-prem run is OPEN until PRP-98 and operator-run gates (`NS_LIVE_APPROVED=1`); gates that did not run are reported OPEN. RPO and RTO values are targets (RTO 4 h, RPO 15 min from `docs/PRD.md`), unmeasured until a drill on that target is evidenced.
- Authorization stays enforced at every query, tool, export, push and action path on every backend; PostgreSQL adapters apply the scope predicate in SQL using fixed, parameterised statements, never generated SQL.
- Follow-up: the licence and image rows named above go into ADR-0002 at PRP-87; the threat-model delta goes into `docs/security/threat-model.md` at PRP-98.
