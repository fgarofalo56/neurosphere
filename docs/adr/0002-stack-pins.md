# ADR-0002: Stack selection and version pins

- Status: accepted (pins re-verified at each PRP-00 run and by Dependabot)
- Date: 2026-10-08
- Deciders: Frank Garofalo
- Closes: gate G11 (`docs/RESEARCH-AND-GATES.md`)

## Context

PRP.md §2 required supported, pinned versions to be selected in Phase 0. The
operator accepted a default stack on 2026-10-08; a research pass the same day
checked current versions, support windows and licences against first-party
registries and Microsoft Learn. Every row below was observed on 2026-10-08
unless stated. Versions are major.minor; exact pins live in `uv.lock` and
`pnpm-lock.yaml`.

## Decision

### Runtimes and package managers

| Component | Pin | Support window | Licence | Source | Note |
|---|---|---|---|---|---|
| Python | 3.12 | EOL 2028-10 | PSF | https://devguide.python.org/versions/ | 3.13 allowed by `requires-python`; 3.12 is the CI target |
| uv | 0.12 | pre-1.0 | MIT/Apache-2.0 | https://pypi.org/project/uv/ | pin minor |
| Node.js | **24 LTS** | 2028-04-30 | MIT | https://github.com/nodejs/Release | Node 22 is in Maintenance (EOL 2027-04-30); the operator's default of 22 was adjusted to 24 |
| pnpm | 11.x | n/a | MIT | https://www.npmjs.com/package/pnpm | installed 11.17; 12.x exists, upgrade via Dependabot |

### Backend

| Component | Pin | Licence | Source | Note |
|---|---|---|---|---|
| FastAPI | 0.143 | MIT | https://pypi.org/project/fastapi/ | 0.x, pin minor |
| Starlette | 1.7 | BSD-3 | https://pypi.org/project/starlette/ | respect FastAPI's range |
| Pydantic | 2.14 | MIT | https://pypi.org/project/pydantic/ | |
| pydantic-settings | 2.15 | MIT | https://pypi.org/project/pydantic-settings/ | |
| uvicorn | 0.54 | BSD-3 | https://pypi.org/project/uvicorn/ | |
| azure-cosmos | 4.17 | MIT | https://pypi.org/project/azure-cosmos/ | hierarchical partition keys need ≥4.6 |
| azure-eventhub | 5.15 | MIT | https://pypi.org/project/azure-eventhub/ | |
| azure-eventhub-checkpointstoreblob-aio | 1.2 | MIT | https://pypi.org/project/azure-eventhub-checkpointstoreblob-aio/ | last release 2025-02; only blob checkpoint store |
| azure-identity | 1.26 | MIT | https://pypi.org/project/azure-identity/ | |
| azure-search-documents | 12.0 | MIT | https://pypi.org/project/azure-search-documents/ | breaking vs 11.x |
| azure-monitor-opentelemetry | 1.8 | MIT | https://pypi.org/project/azure-monitor-opentelemetry/ | |
| opentelemetry-sdk | 1.45 | Apache-2.0 | https://pypi.org/project/opentelemetry-sdk/ | keep contrib (`0.66b`) aligned |
| azure-ai-projects | 2.8 | MIT | https://pypi.org/project/azure-ai-projects/ | Government needs ≥2.0; preview features need `allow_preview=True` |
| openai | 3.26 | Apache-2.0 | https://pypi.org/project/openai/ | |
| mcp | 2.3 | MIT | https://pypi.org/project/mcp/ | spec 2026-07-28; OAuth 2.1 resource-server auth in SDK; set `validate_token_resource` explicitly; DCR deprecated |
| cloudevents | 2.2 | Apache-2.0 | https://pypi.org/project/cloudevents/ | |
| jsonschema | 4.26 | MIT | https://pypi.org/project/jsonschema/ | draft 2020-12; direct runtime dependency of `packages/contracts` and, since PRP-102 (RedactedContent validation), of `packages/core` |
| pytest / pytest-asyncio / hypothesis | 9.1 / 1.4 / 6.168 | MIT / Apache-2.0 / MPL-2.0 | pypi | hypothesis is dev-only (file-level copyleft) |
| ruff / pyright / pip-audit | 0.16 / 1.1.4xx / 2.10 | MIT / MIT / Apache-2.0 | pypi | |
| httpx / respx | 0.28 / 0.23 | BSD-3 | pypi | |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | https://pypi.org/project/cryptography/ | direct runtime dependency of `packages/core` (PRP-102 envelope encryption, AES-GCM); was transitive via `pyjwt[crypto]`; version and licence verified 2026-11-25 from installed package metadata |
| asyncpg | 0.32 | Apache-2.0 | https://pypi.org/project/asyncpg/ | PRP-87 (PostgreSQL adapter, filled by PRP-89); 0.x, pin minor; latest 0.32.0 verified 2026-12-10; musl wheel availability checked by the Alpine image build |
| aiokafka | 0.15 | Apache-2.0 | https://pypi.org/project/aiokafka/ | PRP-87 (Kafka adapter, filled by PRP-90); 0.x, pin minor; latest 0.15.0 verified 2026-12-10 |
| google-cloud-storage | 3.18 | Apache-2.0 | https://pypi.org/project/google-cloud-storage/ | PRP-87 (GCS object-store adapter, filled by PRP-91); latest 3.18.0 verified 2026-12-10 |
| google-auth | 2.63 | Apache-2.0 | https://pypi.org/project/google-auth/ | PRP-87 (GCP workload identity for the cloud auth and model adapters, PRP-93/94/95); latest 2.63.4 verified 2026-12-10 |
| opentelemetry-exporter-otlp-proto-http | 1.30 to <2 (locked 1.45.2) | Apache-2.0 | https://pypi.org/project/opentelemetry-exporter-otlp-proto-http/ | PRP-87 direct dependency of `packages/core` (OTLP/HTTP export for non-Azure targets); PyPI latest 1.46.1 verified 2026-12-10; the lock holds 1.45.2 to match opentelemetry-sdk 1.45 |
| boto3 | 1.44 to <2 | Apache-2.0 | https://pypi.org/project/boto3/ | reused at PRP-62's range by the objectstore, cloudauth and models adapters (PRP-87), driven via `asyncio.to_thread`, no aiobotocore; latest 1.44.22 verified 2026-12-10 |

### Frontend

| Component | Pin | Licence | Source | Note |
|---|---|---|---|---|
| React | 19.3 | MIT | https://www.npmjs.com/package/react | |
| Vite | 8.3 | MIT | https://www.npmjs.com/package/vite | needs Node ≥22.12 |
| TypeScript | **6.0.x** | Apache-2.0 | https://www.npmjs.com/package/typescript | TS 7 is incompatible with typescript-eslint 8.71 (`<6.1`) |
| @fluentui/react-components | 9.74 | MIT | https://www.npmjs.com/package/@fluentui/react-components | peer React `<20` |
| @azure/msal-browser / msal-react | 5.25 / 5.7 | MIT | npm | msal-react peers React `^19.2.1` |
| oidc-client-ts | 3.5 | Apache-2.0 | https://www.npmjs.com/package/oidc-client-ts | generic OIDC sign-in (PRP-93), code flow with PKCE; loaded beside MSAL, one of the two per deployment; brings `jwt-decode` (MIT) |
| sigma / graphology | 4.0 / 0.26 | MIT | npm | WebGL map. **@cosmograph is CC-BY-NC and must not be used** |
| vega-lite / vega-embed / vega-interpreter | 6.5 / 7.3 / current | BSD-3 | npm | Vega compiles expressions with `Function` by default (https://vega.github.io/vega/usage/#csp); untrusted chart plans must use `vega-interpreter`, an allowlist schema, and no `url` data or loader |
| @tanstack/react-query / react-router / zustand | 5.104 / 8.4 / 5.0 | MIT | npm | |
| vitest / @testing-library/react / @playwright/test | 5.0 / 16.3 / 1.64 | MIT / MIT / Apache-2.0 | npm | |
| eslint / typescript-eslint / prettier | 10.12 / 8.71 / 3.9 | MIT | npm | flat config only |
| @modelcontextprotocol/server, /client | 2.3 | Apache-2.0 | https://github.com/modelcontextprotocol/typescript-sdk | v2 replaces `@modelcontextprotocol/sdk` 1.x |

### Infrastructure and tooling

| Component | Pin | Licence | Source | Note |
|---|---|---|---|---|
| Bicep CLI | 0.48 | MIT | https://github.com/Azure/bicep/releases | |
| Azure CLI / azd | 2.91 / 1.35 | MIT | learn.microsoft.com, github.com/Azure/azure-dev | |
| Helm | **4.3** | Apache-2.0 | https://helm.sh/blog/helm-v3-end-of-life/ | Helm 3 security fixes end 2027-02-10; charts target Helm 4 |
| Cosmos DB vNext emulator | `vnext-latest` | Microsoft EULA | https://learn.microsoft.com/azure/cosmos-db/emulator-linux | GA June 2026; no auth, no sprocs/triggers/UDF, no range/composite/spatial index, no RU accounting; change feed supported |
| Event Hubs emulator | `latest` | Microsoft EULA (`ACCEPT_EULA=Y`) | https://learn.microsoft.com/azure/event-hubs/overview-emulator | GA status unverified; SAS only, 1 namespace / 10 hubs, no persistence, needs Azurite |
| Azurite | `latest` | MIT | https://learn.microsoft.com/azure/storage/common/storage-use-azurite | Table preview; no ADLS Gen2 |
| MkDocs Material | 9.7.x | MIT | https://squidfunk.github.io/mkdocs-material/ | **EOL scheduled 2026-11-05**; Insiders split removed in 9.7. PRP-25 evaluates Zensical (MIT, same authors) before building the site |
| gitleaks | 8.30.1 binary, sha256 `551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb` | MIT | https://github.com/gitleaks/gitleaks/releases | gitleaks-action needs a licence on org repos; binary used instead |
| syft | 1.54.1 linux_amd64 binary, sha256 `c069905b391cc4c20a5ba65ad5c10be2a7ba074f8ea6ad203e24d14e303dad47` | Apache-2.0 | https://github.com/anchore/syft/releases | SBOM in `.github/workflows/security.yml` (PRP-12); binary, not anchore/sbom-action |
| Trivy | 0.76.0 linux_amd64 binary, sha256 `e24b1c51293c1b15e4ba8d45bbc7891ba053f90278ec2698f3562c993e145fe7` | Apache-2.0 | https://github.com/aquasecurity/trivy/releases | Image and lockfile scans, HIGH/CRITICAL blocking (PRP-12). Outside the 2026 compromised range 0.69.4-0.69.6 (GHSA-69fq-xp46-6x23); binary, not trivy-action |
| Grype | 0.120.1 linux_amd64 binary, sha256 `0a9ee97ef5ae2ee953b0a80098105052e846cdbe319a57d808b519c33cd1343d` | Apache-2.0 | https://github.com/anchore/grype/releases | Image and source scans, `--fail-on high` (PRP-12); binary, not anchore/scan-action |
| GitHub Actions | checkout v7, setup-python v7, setup-node v7, pnpm/action-setup v6, codeql-action v4, astral-sh/setup-uv v7 | MIT | github.com | Dependabot keeps majors current |
| OpenTofu | 1.13.11 | MPL-2.0 | https://github.com/opentofu/opentofu/releases | portable IaC for AWS/GCP/on-prem targets; release 2026-11-30, verified 2026-12-10 |
| Terraform AWS provider | 6.75.0 | MPL-2.0 | https://github.com/hashicorp/terraform-provider-aws/releases | used via OpenTofu; release 2026-12-03, verified 2026-12-10 |
| Terraform Google provider | 8.12.0 | MPL-2.0 | https://github.com/hashicorp/terraform-provider-google/releases | used via OpenTofu; release 2026-11-17, verified 2026-12-10 |
| kind | 0.33.0 | Apache-2.0 | https://github.com/kubernetes-sigs/kind/releases | local Kubernetes for portable-backend tests; release 2026-08-26, verified 2026-12-10 |
| CloudNativePG | 1.31.0 | Apache-2.0 | https://github.com/cloudnative-pg/cloudnative-pg/releases | PostgreSQL operator for the on-prem target; release 2026-12-10, verified 2026-12-10 |
| Strimzi | 1.3.1 | Apache-2.0 | https://github.com/strimzi/strimzi-kafka-operator/releases | Kafka operator for the on-prem target; release 2026-11-04, verified 2026-12-10 |
| apache/kafka image | 4.4.0 | Apache-2.0 | https://hub.docker.com/r/apache/kafka | Kafka broker for portable tests; newest non-rc tag on Docker Hub, verified 2026-12-10 |
| PostgreSQL | 19.0 (18.7 previous major) | PostgreSQL Licence | https://www.postgresql.org/support/versioning/ | database for portable targets; versions.json verified 2026-12-10 (19 current, EOL 2031-11-19); minimum supported major is 18, tested on the postgres:18.7-alpine image (PRP-89, owner decision 2026-12-12) |
| MinIO | RELEASE.2025-10-15T17-29-55Z | AGPL-3.0 | https://github.com/minio/minio/releases | S3-compatible server run by the customer; no MinIO code is linked or distributed in NeuroSphere, clients speak S3 over the network; alternative SeaweedFS 4.57 (Apache-2.0, https://github.com/seaweedfs/seaweedfs/releases); latest MinIO release 2025-10-16, verified 2026-12-10 |
| Keycloak | 26.8.2 | Apache-2.0 | https://github.com/keycloak/keycloak/releases | OIDC provider for on-prem and air-gapped targets; release 2026-11-05, verified 2026-12-10 |
| OpenBao | 2.7.3 | MPL-2.0 | https://github.com/openbao/openbao/releases | secret store for on-prem and air-gapped targets; release 2026-11-19, verified 2026-12-10 |
| OpenTelemetry Collector contrib image | 0.166.0 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-collector-releases/releases | telemetry pipeline for non-Azure targets; release 2026-11-24, verified 2026-12-10 |

## Consequences

- PRP-00 writes these pins into the member `pyproject.toml` / `package.json`
  files and expands this table to every lockfile dependency with licence and EOL.
- Dependabot `cooldown` (7 days minor, 14 days major) prevents same-day adoption
  of new releases.
- Any PRP that adds a runtime dependency with a non-permissive licence
  (copyleft, non-commercial, EULA) must add a row here and get operator approval.

## References

- Research pass 2026-10-08, summarised in `docs/RESEARCH-AND-GATES.md`.
- MCP versioning: https://modelcontextprotocol.io/specification/versioning

## Appendix: dependency and tooling register (PRP-00 item 4)

The decision tables above are unchanged. This appendix records every dependency in
`uv.lock` and `pnpm-lock.yaml` with its resolved version, licence and scope, plus the
runtime tooling that is not a lockfile dependency. The same data, with a support note per
package, is in `docs/licenses.md`. Licences are read from locally installed metadata only;
`python scripts/licenses_report.py --check` (CI planning job) fails on an `UNKNOWN` licence,
on a non-permissive licence (copyleft, non-commercial, EULA) that is not allowlisted with a
reason, on `@cosmograph/*`, and when either generated file is stale. MPL-2.0 is accepted
only when the package is dev-only (hypothesis, for example).

### Appendix A: lockfile dependencies (generated; do not edit between the markers)

<!-- BEGIN licences-register (generated by scripts/licenses_report.py) -->

#### Python (uv.lock): 187 packages

| Component | Pin | Licence | Source | Note |
|---|---|---|---|---|
| aiohappyeyeballs | 2.7.1 | PSF-2.0 | https://pypi.org/project/aiohappyeyeballs/ | runtime; no EOL published locally; Dependabot tracks releases |
| aiohttp | 3.14.5 | Apache-2.0 AND MIT | https://pypi.org/project/aiohttp/ | runtime; no EOL published locally; Dependabot tracks releases |
| aiokafka | 0.15.0 | Apache-2.0 | https://pypi.org/project/aiokafka/ | runtime; 0.x: minor releases may break; no support window recorded |
| aiosignal | 1.4.0 | Apache-2.0 | https://pypi.org/project/aiosignal/ | runtime; no EOL published locally; Dependabot tracks releases |
| annotated-doc | 0.0.5 | MIT | https://pypi.org/project/annotated-doc/ | runtime; 0.x: minor releases may break; no support window recorded |
| annotated-types | 0.8.0 | MIT | https://pypi.org/project/annotated-types/ | runtime; 0.x: minor releases may break; no support window recorded |
| anyio | 4.15.1 | MIT | https://pypi.org/project/anyio/ | runtime; no EOL published locally; Dependabot tracks releases |
| argcomplete | 3.7.2 | Apache-2.0 | https://pypi.org/project/argcomplete/ | dev-only; no EOL published locally; Dependabot tracks releases |
| asgiref | 3.12.1 | BSD-3-Clause | https://pypi.org/project/asgiref/ | runtime; no EOL published locally; Dependabot tracks releases |
| asyncpg | 0.32.0 | Apache-2.0 | https://pypi.org/project/asyncpg/ | runtime; 0.x: minor releases may break; no support window recorded |
| attrs | 26.1.0 | MIT | https://pypi.org/project/attrs/ | runtime; no EOL published locally; Dependabot tracks releases |
| azure-core | 1.41.0 | MIT | https://pypi.org/project/azure-core/ | runtime; no EOL published locally; Dependabot tracks releases |
| azure-core-tracing-opentelemetry | 1.0.0b13 | MIT | https://pypi.org/project/azure-core-tracing-opentelemetry/ | runtime; pre-release version; no support window recorded |
| azure-cosmos | 4.17.2 | MIT | https://pypi.org/project/azure-cosmos/ | runtime; no EOL published locally; Dependabot tracks releases |
| azure-eventhub | 5.15.1 | MIT | https://pypi.org/project/azure-eventhub/ | runtime; no EOL published locally; Dependabot tracks releases |
| azure-eventhub-checkpointstoreblob-aio | 1.2.0 | MIT | https://pypi.org/project/azure-eventhub-checkpointstoreblob-aio/ | runtime; no EOL published locally; Dependabot tracks releases |
| azure-identity | 1.27.1 | MIT | https://pypi.org/project/azure-identity/ | runtime; no EOL published locally; Dependabot tracks releases |
| azure-monitor-opentelemetry | 1.8.13 | MIT | https://pypi.org/project/azure-monitor-opentelemetry/ | runtime; no EOL published locally; Dependabot tracks releases |
| azure-monitor-opentelemetry-exporter | 1.0.0b61 | MIT | https://pypi.org/project/azure-monitor-opentelemetry-exporter/ | runtime; pre-release version; no support window recorded |
| azure-search-documents | 12.1.0 | MIT | https://pypi.org/project/azure-search-documents/ | runtime; no EOL published locally; Dependabot tracks releases |
| azure-storage-blob | 12.31.1 | MIT | https://pypi.org/project/azure-storage-blob/ | runtime; no EOL published locally; Dependabot tracks releases |
| black | 26.10.1 | MIT | https://pypi.org/project/black/ | dev-only; no EOL published locally; Dependabot tracks releases |
| boolean-py | 5.0 | BSD-2-Clause | https://pypi.org/project/boolean-py/ | dev-only; no EOL published locally; Dependabot tracks releases |
| boto3 | 1.45.0 | Apache-2.0 | https://pypi.org/project/boto3/ | runtime; no EOL published locally; Dependabot tracks releases |
| botocore | 1.45.6 | Apache-2.0 | https://pypi.org/project/botocore/ | runtime; no EOL published locally; Dependabot tracks releases |
| cachecontrol | 0.14.4 | Apache-2.0 | https://pypi.org/project/cachecontrol/ | dev-only; 0.x: minor releases may break; no support window recorded |
| certifi | 2026.10.19 | MPL-2.0 | https://pypi.org/project/certifi/ | runtime; no EOL published locally; Dependabot tracks releases |
| cffi | 2.1.1 | MIT-0 | https://pypi.org/project/cffi/ | runtime; no EOL published locally; Dependabot tracks releases |
| charset-normalizer | 3.5.2 | MIT | https://pypi.org/project/charset-normalizer/ | runtime; no EOL published locally; Dependabot tracks releases |
| click | 8.5.0 | BSD-3-Clause | https://pypi.org/project/click/ | runtime; no EOL published locally; Dependabot tracks releases |
| colorama | 0.4.6 | BSD | https://pypi.org/project/colorama/ | dev-only; 0.x: minor releases may break; no support window recorded |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | https://pypi.org/project/cryptography/ | runtime; no EOL published locally; Dependabot tracks releases |
| cyclonedx-python-lib | 11.12.0 | Apache-2.0 | https://pypi.org/project/cyclonedx-python-lib/ | dev-only; no EOL published locally; Dependabot tracks releases |
| datamodel-code-generator | 0.86.0 | MIT | https://pypi.org/project/datamodel-code-generator/ | dev-only; 0.x: minor releases may break; no support window recorded |
| defusedxml | 0.7.1 | PSF-2.0 | https://pypi.org/project/defusedxml/ | dev-only; 0.x: minor releases may break; no support window recorded |
| execnet | 2.1.2 | MIT | https://pypi.org/project/execnet/ | dev-only; no EOL published locally; Dependabot tracks releases |
| fastapi | 0.165.2 | MIT | https://pypi.org/project/fastapi/ | runtime; 0.x: minor releases may break; no support window recorded |
| filelock | 4.3.3 | MIT | https://pypi.org/project/filelock/ | dev-only; no EOL published locally; Dependabot tracks releases |
| frozenlist | 1.8.0 | Apache-2.0 | https://pypi.org/project/frozenlist/ | runtime; no EOL published locally; Dependabot tracks releases |
| genson | 1.4.0 | MIT | https://pypi.org/project/genson/ | dev-only; no EOL published locally; Dependabot tracks releases |
| google-api-core | 2.46.0 | Apache-2.0 | https://pypi.org/project/google-api-core/ | runtime; no EOL published locally; Dependabot tracks releases |
| google-auth | 2.63.7 | Apache-2.0 | https://pypi.org/project/google-auth/ | runtime; no EOL published locally; Dependabot tracks releases |
| google-cloud-core | 2.9.0 | Apache-2.0 | https://pypi.org/project/google-cloud-core/ | runtime; no EOL published locally; Dependabot tracks releases |
| google-cloud-storage | 3.18.2 | Apache-2.0 | https://pypi.org/project/google-cloud-storage/ | runtime; no EOL published locally; Dependabot tracks releases |
| google-crc32c | 1.9.1 | Apache-2.0 | https://pypi.org/project/google-crc32c/ | runtime; no EOL published locally; Dependabot tracks releases |
| google-resumable-media | 2.11.0 | Apache-2.0 | https://pypi.org/project/google-resumable-media/ | runtime; no EOL published locally; Dependabot tracks releases |
| googleapis-common-protos | 1.76.0 | Apache-2.0 | https://pypi.org/project/googleapis-common-protos/ | runtime; no EOL published locally; Dependabot tracks releases |
| h11 | 0.16.0 | MIT | https://pypi.org/project/h11/ | runtime; 0.x: minor releases may break; no support window recorded |
| httpcore | 1.0.9 | BSD-3-Clause | https://pypi.org/project/httpcore/ | runtime; no EOL published locally; Dependabot tracks releases |
| httpcore2 | 2.16.0 | BSD-3-Clause | https://pypi.org/project/httpcore2/ | runtime; no EOL published locally; Dependabot tracks releases |
| httpx | 0.29.0 | BSD-3-Clause | https://pypi.org/project/httpx/ | runtime; 0.x: minor releases may break; no support window recorded |
| httpx2 | 2.16.0 | BSD-3-Clause | https://pypi.org/project/httpx2/ | runtime; no EOL published locally; Dependabot tracks releases |
| httpx2-jsfetch | 1.0 | BSD-3-Clause | https://pypi.org/project/httpx2-jsfetch/ | runtime; PyPI license_expression, https://pypi.org/project/httpx2-jsfetch/1.0/, retrieved 2026-10-22; locked only for sys_platform == 'emscripten' (mcp -> httpx2, PRP-22) |
| hypothesis | 6.173.3 | MPL-2.0 | https://pypi.org/project/hypothesis/ | dev-only; dev-only: MPL-2.0 is file-level copyleft (ADR-0002) |
| idna | 3.20 | BSD-3-Clause | https://pypi.org/project/idna/ | runtime; no EOL published locally; Dependabot tracks releases |
| inflect | 7.5.0 | MIT | https://pypi.org/project/inflect/ | dev-only; no EOL published locally; Dependabot tracks releases |
| iniconfig | 2.3.1 | MIT | https://pypi.org/project/iniconfig/ | dev-only; no EOL published locally; Dependabot tracks releases |
| isodate | 0.7.2 | BSD | https://pypi.org/project/isodate/ | runtime; 0.x: minor releases may break; no support window recorded |
| isort | 8.0.1 | MIT | https://pypi.org/project/isort/ | dev-only; no EOL published locally; Dependabot tracks releases |
| jinja2 | 3.1.6 | BSD | https://pypi.org/project/jinja2/ | dev-only; no EOL published locally; Dependabot tracks releases |
| jmespath | 1.1.0 | MIT | https://pypi.org/project/jmespath/ | runtime; no EOL published locally; Dependabot tracks releases |
| jsonschema | 4.26.0 | MIT | https://pypi.org/project/jsonschema/ | runtime; no EOL published locally; Dependabot tracks releases |
| jsonschema-specifications | 2025.9.1 | MIT | https://pypi.org/project/jsonschema-specifications/ | runtime; no EOL published locally; Dependabot tracks releases |
| license-expression | 30.4.4 | Apache-2.0 | https://pypi.org/project/license-expression/ | dev-only; no EOL published locally; Dependabot tracks releases |
| markdown-it-py | 4.2.0 | MIT | https://pypi.org/project/markdown-it-py/ | dev-only; no EOL published locally; Dependabot tracks releases |
| markupsafe | 3.0.4 | BSD-3-Clause | https://pypi.org/project/markupsafe/ | dev-only; no EOL published locally; Dependabot tracks releases |
| mcp | 2.3.0 | MIT | https://pypi.org/project/mcp/ | runtime; no EOL published locally; Dependabot tracks releases |
| mcp-types | 2.3.0 | MIT | https://pypi.org/project/mcp-types/ | runtime; no EOL published locally; Dependabot tracks releases |
| mdurl | 0.1.2 | MIT | https://pypi.org/project/mdurl/ | dev-only; 0.x: minor releases may break; no support window recorded |
| more-itertools | 11.1.0 | MIT | https://pypi.org/project/more-itertools/ | dev-only; no EOL published locally; Dependabot tracks releases |
| msal | 1.39.0 | MIT | https://pypi.org/project/msal/ | runtime; no EOL published locally; Dependabot tracks releases |
| msal-extensions | 1.3.1 | MIT | https://pypi.org/project/msal-extensions/ | runtime; no EOL published locally; Dependabot tracks releases |
| msgpack | 1.2.3 | Apache-2.0 | https://pypi.org/project/msgpack/ | dev-only; no EOL published locally; Dependabot tracks releases |
| msrest | 0.7.1 | MIT | https://pypi.org/project/msrest/ | runtime; 0.x: minor releases may break; no support window recorded |
| multidict | 7.1.0 | Apache-2.0 | https://pypi.org/project/multidict/ | runtime; no EOL published locally; Dependabot tracks releases |
| mypy-extensions | 1.1.0 | MIT | https://pypi.org/project/mypy-extensions/ | dev-only; no EOL published locally; Dependabot tracks releases |
| neurosphere-adapters-cloudauth | 0.0.0 | first-party | workspace | first-party |
| neurosphere-adapters-kafka | 0.0.0 | first-party | workspace | first-party |
| neurosphere-adapters-models | 0.0.0 | first-party | workspace | first-party |
| neurosphere-adapters-objectstore | 0.0.0 | first-party | workspace | first-party |
| neurosphere-adapters-postgres | 0.0.0 | first-party | workspace | first-party |
| neurosphere-agent | 0.0.0 | first-party | workspace | first-party |
| neurosphere-api | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-anthropic-claude | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-apim-gateway | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-aws-bedrock | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-azure-billing | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-azure-monitor | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-cursor | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-entra-identity | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-entra-shadow-ai | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-foundry | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-foundry-actions | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-github-copilot | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-github-issues | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-m365-copilot | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-openai-enterprise | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-otel-generic | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-purview | 0.0.0 | first-party | workspace | first-party |
| neurosphere-connector-unity-catalog | 0.0.0 | first-party | workspace | first-party |
| neurosphere-contracts | 0.0.0 | first-party | workspace | first-party |
| neurosphere-core | 0.0.0 | first-party | workspace | first-party |
| neurosphere-docs-assistant | 0.0.0 | first-party | workspace | first-party |
| neurosphere-workers | 0.0.0 | first-party | workspace | first-party |
| neurosphere-workspace | 0.0.0 | first-party | workspace | first-party |
| nodeenv | 1.11.0 | BSD | https://pypi.org/project/nodeenv/ | dev-only; no EOL published locally; Dependabot tracks releases |
| oauthlib | 4.0.1 | BSD-3-Clause | https://pypi.org/project/oauthlib/ | runtime; no EOL published locally; Dependabot tracks releases |
| opentelemetry-api | 1.45.3 | Apache-2.0 | https://pypi.org/project/opentelemetry-api/ | runtime; no EOL published locally; Dependabot tracks releases |
| opentelemetry-exporter-http-transport | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-exporter-http-transport/ | runtime; pre-release version; no support window recorded |
| opentelemetry-exporter-otlp-common | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-exporter-otlp-common/ | runtime; pre-release version; no support window recorded |
| opentelemetry-exporter-otlp-proto-common | 1.45.3 | Apache-2.0 | https://pypi.org/project/opentelemetry-exporter-otlp-proto-common/ | runtime; no EOL published locally; Dependabot tracks releases |
| opentelemetry-exporter-otlp-proto-http | 1.45.3 | Apache-2.0 | https://pypi.org/project/opentelemetry-exporter-otlp-proto-http/ | runtime; no EOL published locally; Dependabot tracks releases |
| opentelemetry-instrumentation | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation/ | runtime; pre-release version; no support window recorded |
| opentelemetry-instrumentation-asgi | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation-asgi/ | runtime; pre-release version; no support window recorded |
| opentelemetry-instrumentation-dbapi | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation-dbapi/ | runtime; pre-release version; no support window recorded |
| opentelemetry-instrumentation-django | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation-django/ | runtime; pre-release version; no support window recorded |
| opentelemetry-instrumentation-fastapi | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation-fastapi/ | runtime; pre-release version; no support window recorded |
| opentelemetry-instrumentation-flask | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation-flask/ | runtime; pre-release version; no support window recorded |
| opentelemetry-instrumentation-httpx | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation-httpx/ | runtime; pre-release version; no support window recorded |
| opentelemetry-instrumentation-logging | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation-logging/ | runtime; pre-release version; no support window recorded |
| opentelemetry-instrumentation-psycopg2 | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation-psycopg2/ | runtime; pre-release version; no support window recorded |
| opentelemetry-instrumentation-requests | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation-requests/ | runtime; pre-release version; no support window recorded |
| opentelemetry-instrumentation-urllib | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation-urllib/ | runtime; pre-release version; no support window recorded |
| opentelemetry-instrumentation-urllib3 | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation-urllib3/ | runtime; pre-release version; no support window recorded |
| opentelemetry-instrumentation-wsgi | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-instrumentation-wsgi/ | runtime; pre-release version; no support window recorded |
| opentelemetry-proto | 1.45.3 | Apache-2.0 | https://pypi.org/project/opentelemetry-proto/ | runtime; no EOL published locally; Dependabot tracks releases |
| opentelemetry-resource-detector-azure | 0.4.0 | Apache-2.0 | https://pypi.org/project/opentelemetry-resource-detector-azure/ | runtime; 0.x: minor releases may break; no support window recorded |
| opentelemetry-sdk | 1.45.3 | Apache-2.0 | https://pypi.org/project/opentelemetry-sdk/ | runtime; no EOL published locally; Dependabot tracks releases |
| opentelemetry-semantic-conventions | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-semantic-conventions/ | runtime; pre-release version; no support window recorded |
| opentelemetry-util-http | 0.66b3 | Apache-2.0 | https://pypi.org/project/opentelemetry-util-http/ | runtime; pre-release version; no support window recorded |
| packageurl-python | 0.17.6 | MIT | https://pypi.org/project/packageurl-python/ | dev-only; 0.x: minor releases may break; no support window recorded |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | https://pypi.org/project/packaging/ | runtime; no EOL published locally; Dependabot tracks releases |
| pathspec | 1.1.1 | MPL-2.0 | https://pypi.org/project/pathspec/ | dev-only; no EOL published locally; Dependabot tracks releases |
| pip | 26.2.1 | MIT | https://pypi.org/project/pip/ | dev-only; no EOL published locally; Dependabot tracks releases |
| pip-api | 0.0.35 | Apache-2.0 | https://pypi.org/project/pip-api/ | dev-only; 0.x: minor releases may break; no support window recorded |
| pip-audit | 2.10.1 | Apache-2.0 | https://pypi.org/project/pip-audit/ | dev-only; no EOL published locally; Dependabot tracks releases |
| pip-requirements-parser | 32.0.1 | MIT | https://pypi.org/project/pip-requirements-parser/ | dev-only; no EOL published locally; Dependabot tracks releases |
| platformdirs | 4.12.4 | MIT | https://pypi.org/project/platformdirs/ | dev-only; no EOL published locally; Dependabot tracks releases |
| pluggy | 1.6.0 | MIT | https://pypi.org/project/pluggy/ | dev-only; no EOL published locally; Dependabot tracks releases |
| propcache | 0.5.4 | Apache-2.0 | https://pypi.org/project/propcache/ | runtime; 0.x: minor releases may break; no support window recorded |
| proto-plus | 1.29.0 | Apache-2.0 | https://pypi.org/project/proto-plus/ | runtime; no EOL published locally; Dependabot tracks releases |
| protobuf | 7.37.0 | BSD-3-Clause | https://pypi.org/project/protobuf/ | runtime; no EOL published locally; Dependabot tracks releases |
| psutil | 7.2.2 | BSD-3-Clause | https://pypi.org/project/psutil/ | runtime; no EOL published locally; Dependabot tracks releases |
| py-serializable | 2.1.0 | Apache-2.0 | https://pypi.org/project/py-serializable/ | dev-only; no EOL published locally; Dependabot tracks releases |
| pyasn1 | 0.6.5 | BSD-2-Clause | https://pypi.org/project/pyasn1/ | runtime; 0.x: minor releases may break; no support window recorded |
| pyasn1-modules | 0.4.2 | BSD | https://pypi.org/project/pyasn1-modules/ | runtime; 0.x: minor releases may break; no support window recorded |
| pycparser | 3.11 | BSD-3-Clause | https://pypi.org/project/pycparser/ | runtime; no EOL published locally; Dependabot tracks releases |
| pydantic | 2.14.4 | MIT | https://pypi.org/project/pydantic/ | runtime; no EOL published locally; Dependabot tracks releases |
| pydantic-core | 2.50.5 | MIT | https://pypi.org/project/pydantic-core/ | runtime; no EOL published locally; Dependabot tracks releases |
| pydantic-settings | 2.16.4 | MIT | https://pypi.org/project/pydantic-settings/ | runtime; no EOL published locally; Dependabot tracks releases |
| pygments | 2.21.0 | BSD-2-Clause | https://pypi.org/project/pygments/ | dev-only; no EOL published locally; Dependabot tracks releases |
| pyjwt | 2.15.1 | MIT | https://pypi.org/project/pyjwt/ | runtime; no EOL published locally; Dependabot tracks releases |
| pyparsing | 3.3.3 | MIT | https://pypi.org/project/pyparsing/ | dev-only; no EOL published locally; Dependabot tracks releases |
| pyright | 1.1.414 | MIT | https://pypi.org/project/pyright/ | dev-only; no EOL published locally; Dependabot tracks releases |
| pytest | 9.2.0 | MIT | https://pypi.org/project/pytest/ | dev-only; no EOL published locally; Dependabot tracks releases |
| pytest-asyncio | 1.5.0 | Apache-2.0 | https://pypi.org/project/pytest-asyncio/ | dev-only; no EOL published locally; Dependabot tracks releases |
| pytest-xdist | 3.9.0 | MIT | https://pypi.org/project/pytest-xdist/ | dev-only; no EOL published locally; Dependabot tracks releases |
| python-dateutil | 2.9.0.post0 | Apache-2.0 AND BSD-3-Clause | https://pypi.org/project/python-dateutil/ | runtime; no EOL published locally; Dependabot tracks releases |
| python-dotenv | 1.2.4 | BSD-3-Clause | https://pypi.org/project/python-dotenv/ | runtime; no EOL published locally; Dependabot tracks releases |
| python-multipart | 0.0.32 | Apache-2.0 | https://pypi.org/project/python-multipart/ | runtime; 0.x: minor releases may break; no support window recorded |
| pytokens | 0.4.1 | MIT | https://pypi.org/project/pytokens/ | dev-only; 0.x: minor releases may break; no support window recorded |
| pywin32 | 312 | PSF-2.0 | https://pypi.org/project/pywin32/ | runtime; no EOL published locally; Dependabot tracks releases |
| pyyaml | 6.0.5 | MIT | https://pypi.org/project/pyyaml/ | runtime; no EOL published locally; Dependabot tracks releases |
| referencing | 0.37.0 | MIT | https://pypi.org/project/referencing/ | runtime; 0.x: minor releases may break; no support window recorded |
| requests | 2.34.2 | Apache-2.0 | https://pypi.org/project/requests/ | runtime; no EOL published locally; Dependabot tracks releases |
| requests-oauthlib | 2.0.0 | ISC | https://pypi.org/project/requests-oauthlib/ | runtime; no EOL published locally; Dependabot tracks releases |
| respx | 0.23.1 | BSD-3-Clause | https://pypi.org/project/respx/ | dev-only; 0.x: minor releases may break; no support window recorded |
| rich | 15.0.0 | MIT | https://pypi.org/project/rich/ | dev-only; no EOL published locally; Dependabot tracks releases |
| rpds-py | 2026.9.1 | MIT | https://pypi.org/project/rpds-py/ | runtime; no EOL published locally; Dependabot tracks releases |
| ruff | 0.17.8 | MIT | https://pypi.org/project/ruff/ | dev-only; 0.x: minor releases may break; no support window recorded |
| s3transfer | 0.19.3 | Apache-2.0 | https://pypi.org/project/s3transfer/ | runtime; 0.x: minor releases may break; no support window recorded |
| six | 1.17.0 | MIT | https://pypi.org/project/six/ | runtime; no EOL published locally; Dependabot tracks releases |
| sortedcontainers | 2.4.0 | Apache-2.0 | https://pypi.org/project/sortedcontainers/ | dev-only; no EOL published locally; Dependabot tracks releases |
| sse-starlette | 3.5.0 | BSD-3-Clause | https://pypi.org/project/sse-starlette/ | runtime; no EOL published locally; Dependabot tracks releases |
| starlette | 1.7.0 | BSD-3-Clause | https://pypi.org/project/starlette/ | runtime; no EOL published locally; Dependabot tracks releases |
| tomli | 2.5.0 | MIT | https://pypi.org/project/tomli/ | dev-only; no EOL published locally; Dependabot tracks releases |
| tomli-w | 1.2.0 | MIT | https://pypi.org/project/tomli-w/ | dev-only; no EOL published locally; Dependabot tracks releases |
| truststore | 0.10.5 | MIT | https://pypi.org/project/truststore/ | runtime; 0.x: minor releases may break; no support window recorded |
| typeguard | 4.6.0 | MIT | https://pypi.org/project/typeguard/ | dev-only; no EOL published locally; Dependabot tracks releases |
| typing-extensions | 4.16.0 | PSF-2.0 | https://pypi.org/project/typing-extensions/ | runtime; no EOL published locally; Dependabot tracks releases |
| typing-inspection | 0.4.4 | MIT | https://pypi.org/project/typing-inspection/ | runtime; 0.x: minor releases may break; no support window recorded |
| urllib3 | 2.8.0 | MIT | https://pypi.org/project/urllib3/ | runtime; no EOL published locally; Dependabot tracks releases |
| uvicorn | 0.54.0 | BSD-3-Clause | https://pypi.org/project/uvicorn/ | runtime; 0.x: minor releases may break; no support window recorded |
| websockets | 17.4 | BSD-3-Clause | https://pypi.org/project/websockets/ | runtime; no EOL published locally; Dependabot tracks releases |
| wrapt | 2.5.0 | BSD-2-Clause | https://pypi.org/project/wrapt/ | runtime; no EOL published locally; Dependabot tracks releases |
| yarl | 1.25.1 | Apache-2.0 | https://pypi.org/project/yarl/ | runtime; no EOL published locally; Dependabot tracks releases |

#### npm (pnpm-lock.yaml): 451 packages

| Component | Pin | Licence | Source | Note |
|---|---|---|---|---|
| @adobe/css-tools | 4.5.0 | MIT | https://www.npmjs.com/package/@adobe/css-tools | dev-only; no EOL published locally; Dependabot tracks releases |
| @apidevtools/json-schema-ref-parser | 11.9.3 | MIT | https://www.npmjs.com/package/@apidevtools/json-schema-ref-parser | dev-only; no EOL published locally; Dependabot tracks releases |
| @axe-core/playwright | 4.14.1 | MPL-2.0 | https://www.npmjs.com/package/@axe-core/playwright | dev-only; no EOL published locally; Dependabot tracks releases |
| @azure/msal-browser | 5.31.2 | MIT | https://www.npmjs.com/package/@azure/msal-browser | runtime; no EOL published locally; Dependabot tracks releases |
| @azure/msal-common | 16.18.0 | MIT | https://www.npmjs.com/package/@azure/msal-common | runtime; no EOL published locally; Dependabot tracks releases |
| @azure/msal-react | 5.9.0 | MIT | https://www.npmjs.com/package/@azure/msal-react | runtime; no EOL published locally; Dependabot tracks releases |
| @babel/code-frame | 7.29.7 | MIT | https://www.npmjs.com/package/@babel/code-frame | dev-only; no EOL published locally; Dependabot tracks releases |
| @babel/helper-validator-identifier | 7.29.7 | MIT | https://www.npmjs.com/package/@babel/helper-validator-identifier | dev-only; no EOL published locally; Dependabot tracks releases |
| @babel/runtime | 7.29.10 | MIT | https://www.npmjs.com/package/@babel/runtime | dev-only; no EOL published locally; Dependabot tracks releases |
| @babel/runtime | 7.29.16 | MIT | https://www.npmjs.com/package/@babel/runtime | runtime; no EOL published locally; Dependabot tracks releases |
| @cacheable/memory | 2.2.2 | MIT | https://www.npmjs.com/package/@cacheable/memory | dev-only; no EOL published locally; Dependabot tracks releases |
| @cacheable/utils | 2.5.2 | MIT | https://www.npmjs.com/package/@cacheable/utils | dev-only; no EOL published locally; Dependabot tracks releases |
| @emotion/hash | 0.9.2 | MIT | https://www.npmjs.com/package/@emotion/hash | runtime; 0.x: minor releases may break; no support window recorded |
| @eslint-community/eslint-utils | 4.10.1 | MIT | https://www.npmjs.com/package/@eslint-community/eslint-utils | dev-only; no EOL published locally; Dependabot tracks releases |
| @eslint-community/regexpp | 4.12.4 | MIT | https://www.npmjs.com/package/@eslint-community/regexpp | dev-only; no EOL published locally; Dependabot tracks releases |
| @eslint/config-array | 0.23.7 | Apache-2.0 | https://www.npmjs.com/package/@eslint/config-array | dev-only; 0.x: minor releases may break; no support window recorded |
| @eslint/config-helpers | 0.7.0 | Apache-2.0 | https://www.npmjs.com/package/@eslint/config-helpers | dev-only; 0.x: minor releases may break; no support window recorded |
| @eslint/core | 1.2.1 | Apache-2.0 | https://www.npmjs.com/package/@eslint/core | dev-only; no EOL published locally; Dependabot tracks releases |
| @eslint/js | 10.0.1 | MIT | https://www.npmjs.com/package/@eslint/js | dev-only; no EOL published locally; Dependabot tracks releases |
| @eslint/object-schema | 3.0.5 | Apache-2.0 | https://www.npmjs.com/package/@eslint/object-schema | dev-only; no EOL published locally; Dependabot tracks releases |
| @eslint/plugin-kit | 0.7.3 | Apache-2.0 | https://www.npmjs.com/package/@eslint/plugin-kit | dev-only; 0.x: minor releases may break; no support window recorded |
| @exodus/bytes | 1.16.0 | MIT | https://www.npmjs.com/package/@exodus/bytes | dev-only; no EOL published locally; Dependabot tracks releases |
| @floating-ui/core | 1.8.0 | MIT | https://www.npmjs.com/package/@floating-ui/core | runtime; no EOL published locally; Dependabot tracks releases |
| @floating-ui/devtools | 0.2.3 | MIT | https://www.npmjs.com/package/@floating-ui/devtools | runtime; 0.x: minor releases may break; no support window recorded |
| @floating-ui/dom | 1.8.0 | MIT | https://www.npmjs.com/package/@floating-ui/dom | runtime; no EOL published locally; Dependabot tracks releases |
| @floating-ui/utils | 0.2.12 | MIT | https://www.npmjs.com/package/@floating-ui/utils | runtime; 0.x: minor releases may break; no support window recorded |
| @fluentui/keyboard-keys | 9.0.10 | MIT | https://www.npmjs.com/package/@fluentui/keyboard-keys | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/priority-overflow | 9.4.4 | MIT | https://www.npmjs.com/package/@fluentui/priority-overflow | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-accordion | 9.12.6 | MIT | https://www.npmjs.com/package/@fluentui/react-accordion | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-alert | 9.0.2-beta.1 | MIT | https://www.npmjs.com/package/@fluentui/react-alert | runtime; pre-release version; no support window recorded |
| @fluentui/react-aria | 9.17.17 | MIT | https://www.npmjs.com/package/@fluentui/react-aria | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-avatar | 9.11.11 | MIT | https://www.npmjs.com/package/@fluentui/react-avatar | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-badge | 9.5.9 | MIT | https://www.npmjs.com/package/@fluentui/react-badge | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-breadcrumb | 9.4.9 | MIT | https://www.npmjs.com/package/@fluentui/react-breadcrumb | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-button | 9.11.4 | MIT | https://www.npmjs.com/package/@fluentui/react-button | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-card | 9.7.5 | MIT | https://www.npmjs.com/package/@fluentui/react-card | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-carousel | 9.9.17 | MIT | https://www.npmjs.com/package/@fluentui/react-carousel | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-checkbox | 9.6.7 | MIT | https://www.npmjs.com/package/@fluentui/react-checkbox | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-color-picker | 9.3.4 | MIT | https://www.npmjs.com/package/@fluentui/react-color-picker | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-combobox | 9.17.10 | MIT | https://www.npmjs.com/package/@fluentui/react-combobox | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-components | 9.75.3 | MIT | https://www.npmjs.com/package/@fluentui/react-components | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-context-selector | 9.2.22 | MIT | https://www.npmjs.com/package/@fluentui/react-context-selector | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-dialog | 9.18.7 | MIT | https://www.npmjs.com/package/@fluentui/react-dialog | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-divider | 9.7.7 | MIT | https://www.npmjs.com/package/@fluentui/react-divider | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-drawer | 9.13.6 | MIT | https://www.npmjs.com/package/@fluentui/react-drawer | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-field | 9.5.7 | MIT | https://www.npmjs.com/package/@fluentui/react-field | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-icons | 2.0.347 | MIT | https://www.npmjs.com/package/@fluentui/react-icons | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-image | 9.4.7 | MIT | https://www.npmjs.com/package/@fluentui/react-image | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-infobutton | 9.0.1-beta.1 | MIT | https://www.npmjs.com/package/@fluentui/react-infobutton | runtime; pre-release version; no support window recorded |
| @fluentui/react-infolabel | 9.4.29 | MIT | https://www.npmjs.com/package/@fluentui/react-infolabel | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-input | 9.8.10 | MIT | https://www.npmjs.com/package/@fluentui/react-input | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-jsx-runtime | 9.4.8 | MIT | https://www.npmjs.com/package/@fluentui/react-jsx-runtime | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-label | 9.4.7 | MIT | https://www.npmjs.com/package/@fluentui/react-label | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-link | 9.8.7 | MIT | https://www.npmjs.com/package/@fluentui/react-link | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-list | 9.7.1 | MIT | https://www.npmjs.com/package/@fluentui/react-list | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-menu | 9.25.10 | MIT | https://www.npmjs.com/package/@fluentui/react-menu | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-message-bar | 9.7.10 | MIT | https://www.npmjs.com/package/@fluentui/react-message-bar | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-motion | 9.16.6 | MIT | https://www.npmjs.com/package/@fluentui/react-motion | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-motion-components-preview | 0.15.11 | MIT | https://www.npmjs.com/package/@fluentui/react-motion-components-preview | runtime; 0.x: minor releases may break; no support window recorded |
| @fluentui/react-nav | 9.4.11 | MIT | https://www.npmjs.com/package/@fluentui/react-nav | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-overflow | 9.9.6 | MIT | https://www.npmjs.com/package/@fluentui/react-overflow | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-persona | 9.7.13 | MIT | https://www.npmjs.com/package/@fluentui/react-persona | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-popover | 9.14.11 | MIT | https://www.npmjs.com/package/@fluentui/react-popover | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-portal | 9.8.18 | MIT | https://www.npmjs.com/package/@fluentui/react-portal | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-positioning | 9.23.5 | MIT | https://www.npmjs.com/package/@fluentui/react-positioning | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-progress | 9.5.8 | MIT | https://www.npmjs.com/package/@fluentui/react-progress | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-provider | 9.22.24 | MIT | https://www.npmjs.com/package/@fluentui/react-provider | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-radio | 9.6.8 | MIT | https://www.npmjs.com/package/@fluentui/react-radio | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-rating | 9.4.9 | MIT | https://www.npmjs.com/package/@fluentui/react-rating | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-search | 9.4.10 | MIT | https://www.npmjs.com/package/@fluentui/react-search | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-select | 9.5.9 | MIT | https://www.npmjs.com/package/@fluentui/react-select | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-shared-contexts | 9.26.5 | MIT | https://www.npmjs.com/package/@fluentui/react-shared-contexts | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-skeleton | 9.7.8 | MIT | https://www.npmjs.com/package/@fluentui/react-skeleton | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-slider | 9.6.9 | MIT | https://www.npmjs.com/package/@fluentui/react-slider | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-spinbutton | 9.6.9 | MIT | https://www.npmjs.com/package/@fluentui/react-spinbutton | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-spinner | 9.8.8 | MIT | https://www.npmjs.com/package/@fluentui/react-spinner | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-swatch-picker | 9.6.4 | MIT | https://www.npmjs.com/package/@fluentui/react-swatch-picker | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-switch | 9.7.8 | MIT | https://www.npmjs.com/package/@fluentui/react-switch | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-table | 9.20.0 | MIT | https://www.npmjs.com/package/@fluentui/react-table | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-tabs | 9.12.7 | MIT | https://www.npmjs.com/package/@fluentui/react-tabs | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-tabster | 9.26.20 | MIT | https://www.npmjs.com/package/@fluentui/react-tabster | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-tag-picker | 9.11.0 | MIT | https://www.npmjs.com/package/@fluentui/react-tag-picker | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-tags | 9.9.10 | MIT | https://www.npmjs.com/package/@fluentui/react-tags | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-teaching-popover | 9.7.10 | MIT | https://www.npmjs.com/package/@fluentui/react-teaching-popover | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-text | 9.6.22 | MIT | https://www.npmjs.com/package/@fluentui/react-text | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-textarea | 9.7.9 | MIT | https://www.npmjs.com/package/@fluentui/react-textarea | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-theme | 9.2.3 | MIT | https://www.npmjs.com/package/@fluentui/react-theme | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-toast | 9.8.6 | MIT | https://www.npmjs.com/package/@fluentui/react-toast | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-toolbar | 9.8.8 | MIT | https://www.npmjs.com/package/@fluentui/react-toolbar | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-tooltip | 9.10.9 | MIT | https://www.npmjs.com/package/@fluentui/react-tooltip | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-tree | 9.17.2 | MIT | https://www.npmjs.com/package/@fluentui/react-tree | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-utilities | 9.27.1 | MIT | https://www.npmjs.com/package/@fluentui/react-utilities | runtime; no EOL published locally; Dependabot tracks releases |
| @fluentui/react-virtualizer | 9.0.0-alpha.116 | MIT | https://www.npmjs.com/package/@fluentui/react-virtualizer | runtime; pre-release version; no support window recorded |
| @fluentui/tokens | 1.0.0-alpha.25 | MIT | https://www.npmjs.com/package/@fluentui/tokens | runtime; pre-release version; no support window recorded |
| @griffel/core | 1.21.4 | MIT | https://www.npmjs.com/package/@griffel/core | runtime; no EOL published locally; Dependabot tracks releases |
| @griffel/react | 1.7.8 | MIT | https://www.npmjs.com/package/@griffel/react | runtime; no EOL published locally; Dependabot tracks releases |
| @griffel/style-types | 1.4.3 | MIT | https://www.npmjs.com/package/@griffel/style-types | runtime; no EOL published locally; Dependabot tracks releases |
| @humanfs/core | 0.19.2 | Apache-2.0 | https://www.npmjs.com/package/@humanfs/core | dev-only; 0.x: minor releases may break; no support window recorded |
| @humanfs/node | 0.16.8 | Apache-2.0 | https://www.npmjs.com/package/@humanfs/node | dev-only; 0.x: minor releases may break; no support window recorded |
| @humanfs/types | 0.15.0 | Apache-2.0 | https://www.npmjs.com/package/@humanfs/types | dev-only; 0.x: minor releases may break; no support window recorded |
| @humanwhocodes/module-importer | 1.0.1 | Apache-2.0 | https://www.npmjs.com/package/@humanwhocodes/module-importer | dev-only; no EOL published locally; Dependabot tracks releases |
| @humanwhocodes/retry | 0.4.3 | Apache-2.0 | https://www.npmjs.com/package/@humanwhocodes/retry | dev-only; 0.x: minor releases may break; no support window recorded |
| @inquirer/ansi | 2.1.2 | MIT | https://www.npmjs.com/package/@inquirer/ansi | dev-only; no EOL published locally; Dependabot tracks releases |
| @inquirer/confirm | 6.4.2 | MIT | https://www.npmjs.com/package/@inquirer/confirm | dev-only; no EOL published locally; Dependabot tracks releases |
| @inquirer/core | 12.1.2 | MIT | https://www.npmjs.com/package/@inquirer/core | dev-only; no EOL published locally; Dependabot tracks releases |
| @inquirer/figures | 2.1.1 | MIT | https://www.npmjs.com/package/@inquirer/figures | dev-only; no EOL published locally; Dependabot tracks releases |
| @inquirer/type | 4.3.2 | MIT | https://www.npmjs.com/package/@inquirer/type | dev-only; no EOL published locally; Dependabot tracks releases |
| @isaacs/nonrecursive-glob-match | 1.1.9 | BlueOak-1.0.0 | https://www.npmjs.com/package/@isaacs/nonrecursive-glob-match | dev-only; no EOL published locally; Dependabot tracks releases |
| @jridgewell/resolve-uri | 3.1.3 | MIT | https://www.npmjs.com/package/@jridgewell/resolve-uri | dev-only; no EOL published locally; Dependabot tracks releases |
| @jridgewell/sourcemap-codec | 1.6.0 | MIT | https://www.npmjs.com/package/@jridgewell/sourcemap-codec | dev-only; no EOL published locally; Dependabot tracks releases |
| @jridgewell/trace-mapping | 0.3.31 | MIT | https://www.npmjs.com/package/@jridgewell/trace-mapping | dev-only; 0.x: minor releases may break; no support window recorded |
| @jsdevtools/ono | 7.1.3 | MIT | https://www.npmjs.com/package/@jsdevtools/ono | dev-only; no EOL published locally; Dependabot tracks releases |
| @keyv/bigmap | 1.3.1 | MIT | https://www.npmjs.com/package/@keyv/bigmap | dev-only; no EOL published locally; Dependabot tracks releases |
| @keyv/serialize | 1.1.1 | MIT | https://www.npmjs.com/package/@keyv/serialize | dev-only; no EOL published locally; Dependabot tracks releases |
| @msw/url | 0.1.3 | MIT | https://www.npmjs.com/package/@msw/url | dev-only; 0.x: minor releases may break; no support window recorded |
| @mswjs/interceptors | 0.45.15 | MIT | https://www.npmjs.com/package/@mswjs/interceptors | dev-only; 0.x: minor releases may break; no support window recorded |
| @open-draft/until | 3.0.1 | MIT | https://www.npmjs.com/package/@open-draft/until | dev-only; no EOL published locally; Dependabot tracks releases |
| @oxc-project/types | 0.161.0 | MIT | https://www.npmjs.com/package/@oxc-project/types | dev-only; 0.x: minor releases may break; no support window recorded |
| @playwright/test | 1.66.0 | Apache-2.0 | https://www.npmjs.com/package/@playwright/test | dev-only; no EOL published locally; Dependabot tracks releases |
| @remix-run/route-pattern | 0.22.1 | MIT | https://www.npmjs.com/package/@remix-run/route-pattern | runtime; 0.x: minor releases may break; no support window recorded |
| @rolldown/binding-android-arm-eabi | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-android-arm-eabi | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-android-arm64 | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-android-arm64 | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-darwin-arm64 | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-darwin-arm64 | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-darwin-x64 | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-darwin-x64 | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-freebsd-x64 | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-freebsd-x64 | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-linux-arm-gnueabihf | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-linux-arm-gnueabihf | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-linux-arm64-gnu | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-linux-arm64-gnu | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-linux-arm64-musl | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-linux-arm64-musl | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-linux-ppc64-gnu | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-linux-ppc64-gnu | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-linux-s390x-gnu | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-linux-s390x-gnu | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-linux-x64-gnu | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-linux-x64-gnu | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-linux-x64-musl | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-linux-x64-musl | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-openharmony-arm64 | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-openharmony-arm64 | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-wasm32-wasi | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-wasm32-wasi | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-win32-arm64-msvc | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-win32-arm64-msvc | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/binding-win32-x64-msvc | 1.4.0 | MIT | https://www.npmjs.com/package/@rolldown/binding-win32-x64-msvc | dev-only; no EOL published locally; Dependabot tracks releases |
| @rolldown/pluginutils | 1.1.2 | MIT | https://www.npmjs.com/package/@rolldown/pluginutils | dev-only; no EOL published locally; Dependabot tracks releases |
| @swc/helpers | 0.5.24 | Apache-2.0 | https://www.npmjs.com/package/@swc/helpers | runtime; 0.x: minor releases may break; no support window recorded |
| @tanstack/query-core | 5.108.9 | MIT | https://www.npmjs.com/package/@tanstack/query-core | runtime; no EOL published locally; Dependabot tracks releases |
| @tanstack/react-query | 5.108.9 | MIT | https://www.npmjs.com/package/@tanstack/react-query | runtime; no EOL published locally; Dependabot tracks releases |
| @testing-library/dom | 10.4.2 | MIT | https://www.npmjs.com/package/@testing-library/dom | dev-only; no EOL published locally; Dependabot tracks releases |
| @testing-library/jest-dom | 8.0.0 | MIT | https://www.npmjs.com/package/@testing-library/jest-dom | dev-only; no EOL published locally; Dependabot tracks releases |
| @testing-library/react | 16.3.3 | MIT | https://www.npmjs.com/package/@testing-library/react | dev-only; no EOL published locally; Dependabot tracks releases |
| @testing-library/user-event | 14.6.15 | MIT | https://www.npmjs.com/package/@testing-library/user-event | dev-only; no EOL published locally; Dependabot tracks releases |
| @types/aria-query | 5.0.4 | MIT | https://www.npmjs.com/package/@types/aria-query | dev-only; no EOL published locally; Dependabot tracks releases |
| @types/chai | 5.2.3 | MIT | https://www.npmjs.com/package/@types/chai | dev-only; no EOL published locally; Dependabot tracks releases |
| @types/debug | 4.1.13 | MIT | https://www.npmjs.com/package/@types/debug | dev-only; no EOL published locally; Dependabot tracks releases |
| @types/deep-eql | 4.0.2 | MIT | https://www.npmjs.com/package/@types/deep-eql | dev-only; no EOL published locally; Dependabot tracks releases |
| @types/estree | 1.0.11 | MIT | https://www.npmjs.com/package/@types/estree | runtime; no EOL published locally; Dependabot tracks releases |
| @types/geojson | 7946.0.16 | MIT | https://www.npmjs.com/package/@types/geojson | runtime; no EOL published locally; Dependabot tracks releases |
| @types/json-schema | 7.0.15 | MIT | https://www.npmjs.com/package/@types/json-schema | dev-only; no EOL published locally; Dependabot tracks releases |
| @types/lodash | 4.17.26 | MIT | https://www.npmjs.com/package/@types/lodash | dev-only; no EOL published locally; Dependabot tracks releases |
| @types/ms | 2.1.0 | MIT | https://www.npmjs.com/package/@types/ms | dev-only; no EOL published locally; Dependabot tracks releases |
| @types/node | 26.6.12 | MIT | https://www.npmjs.com/package/@types/node | dev-only; no EOL published locally; Dependabot tracks releases |
| @types/react | 19.3.4 | MIT | https://www.npmjs.com/package/@types/react | runtime; no EOL published locally; Dependabot tracks releases |
| @types/react-dom | 19.3.0 | MIT | https://www.npmjs.com/package/@types/react-dom | runtime; no EOL published locally; Dependabot tracks releases |
| @types/set-cookie-parser | 2.4.10 | MIT | https://www.npmjs.com/package/@types/set-cookie-parser | dev-only; no EOL published locally; Dependabot tracks releases |
| @typescript-eslint/eslint-plugin | 8.76.0 | MIT | https://www.npmjs.com/package/@typescript-eslint/eslint-plugin | dev-only; no EOL published locally; Dependabot tracks releases |
| @typescript-eslint/parser | 8.76.0 | MIT | https://www.npmjs.com/package/@typescript-eslint/parser | dev-only; no EOL published locally; Dependabot tracks releases |
| @typescript-eslint/project-service | 8.76.0 | MIT | https://www.npmjs.com/package/@typescript-eslint/project-service | dev-only; no EOL published locally; Dependabot tracks releases |
| @typescript-eslint/scope-manager | 8.76.0 | MIT | https://www.npmjs.com/package/@typescript-eslint/scope-manager | dev-only; no EOL published locally; Dependabot tracks releases |
| @typescript-eslint/tsconfig-utils | 8.76.0 | MIT | https://www.npmjs.com/package/@typescript-eslint/tsconfig-utils | dev-only; no EOL published locally; Dependabot tracks releases |
| @typescript-eslint/type-utils | 8.76.0 | MIT | https://www.npmjs.com/package/@typescript-eslint/type-utils | dev-only; no EOL published locally; Dependabot tracks releases |
| @typescript-eslint/types | 8.76.0 | MIT | https://www.npmjs.com/package/@typescript-eslint/types | dev-only; no EOL published locally; Dependabot tracks releases |
| @typescript-eslint/typescript-estree | 8.76.0 | MIT | https://www.npmjs.com/package/@typescript-eslint/typescript-estree | dev-only; no EOL published locally; Dependabot tracks releases |
| @typescript-eslint/utils | 8.76.0 | MIT | https://www.npmjs.com/package/@typescript-eslint/utils | dev-only; no EOL published locally; Dependabot tracks releases |
| @typescript-eslint/visitor-keys | 8.76.0 | MIT | https://www.npmjs.com/package/@typescript-eslint/visitor-keys | dev-only; no EOL published locally; Dependabot tracks releases |
| @vitejs/plugin-react | 6.3.1 | MIT | https://www.npmjs.com/package/@vitejs/plugin-react | dev-only; no EOL published locally; Dependabot tracks releases |
| @vitest/mocker | 5.1.2 | MIT | https://www.npmjs.com/package/@vitest/mocker | dev-only; no EOL published locally; Dependabot tracks releases |
| @vitest/spy | 5.1.2 | MIT | https://www.npmjs.com/package/@vitest/spy | dev-only; no EOL published locally; Dependabot tracks releases |
| acorn | 8.19.2 | MIT | https://www.npmjs.com/package/acorn | dev-only; no EOL published locally; Dependabot tracks releases |
| acorn-jsx | 5.3.2 | MIT | https://www.npmjs.com/package/acorn-jsx | dev-only; no EOL published locally; Dependabot tracks releases |
| ajv | 6.15.0 | MIT | https://www.npmjs.com/package/ajv | dev-only; no EOL published locally; Dependabot tracks releases |
| ajv | 8.20.0 | MIT | https://www.npmjs.com/package/ajv | runtime; no EOL published locally; Dependabot tracks releases |
| ansi-regex | 5.0.1 | MIT | https://www.npmjs.com/package/ansi-regex | dev-only; no EOL published locally; Dependabot tracks releases |
| ansi-regex | 6.4.0 | MIT | https://www.npmjs.com/package/ansi-regex | runtime; no EOL published locally; Dependabot tracks releases |
| ansi-styles | 5.2.0 | MIT | https://www.npmjs.com/package/ansi-styles | dev-only; no EOL published locally; Dependabot tracks releases |
| ansi-styles | 6.2.3 | MIT | https://www.npmjs.com/package/ansi-styles | runtime; no EOL published locally; Dependabot tracks releases |
| argparse | 2.0.1 | Python-2.0 | https://www.npmjs.com/package/argparse | dev-only; no EOL published locally; Dependabot tracks releases |
| aria-query | 5.3.0 | Apache-2.0 | https://www.npmjs.com/package/aria-query | dev-only; no EOL published locally; Dependabot tracks releases |
| aria-query | 5.3.2 | Apache-2.0 | https://www.npmjs.com/package/aria-query | dev-only; no EOL published locally; Dependabot tracks releases |
| assertion-error | 2.0.1 | MIT | https://www.npmjs.com/package/assertion-error | dev-only; no EOL published locally; Dependabot tracks releases |
| axe-core | 4.14.0 | MPL-2.0 | https://www.npmjs.com/package/axe-core | dev-only; no EOL published locally; Dependabot tracks releases |
| axe-core | 4.14.1 | MPL-2.0 | https://www.npmjs.com/package/axe-core | dev-only; no EOL published locally; Dependabot tracks releases |
| balanced-match | 4.0.4 | MIT | https://www.npmjs.com/package/balanced-match | dev-only; no EOL published locally; Dependabot tracks releases |
| bcp-47 | 3.0.1 | MIT | https://www.npmjs.com/package/bcp-47 | dev-only; no EOL published locally; Dependabot tracks releases |
| bcp-47-match | 3.0.0 | MIT | https://www.npmjs.com/package/bcp-47-match | dev-only; no EOL published locally; Dependabot tracks releases |
| brace-expansion | 5.1.6 | MIT | https://www.npmjs.com/package/brace-expansion | dev-only; no EOL published locally; Dependabot tracks releases |
| cacheable | 2.6.0 | MIT | https://www.npmjs.com/package/cacheable | dev-only; no EOL published locally; Dependabot tracks releases |
| chai | 6.3.0 | MIT | https://www.npmjs.com/package/chai | dev-only; no EOL published locally; Dependabot tracks releases |
| chalk | 5.6.2 | MIT | https://www.npmjs.com/package/chalk | dev-only; no EOL published locally; Dependabot tracks releases |
| character-entities | 2.0.2 | MIT | https://www.npmjs.com/package/character-entities | dev-only; no EOL published locally; Dependabot tracks releases |
| cli-width | 4.1.0 | ISC | https://www.npmjs.com/package/cli-width | dev-only; no EOL published locally; Dependabot tracks releases |
| cliui | 9.0.1 | ISC | https://www.npmjs.com/package/cliui | runtime; no EOL published locally; Dependabot tracks releases |
| commander | 2.20.3 | MIT | https://www.npmjs.com/package/commander | runtime; no EOL published locally; Dependabot tracks releases |
| commander | 7.2.0 | MIT | https://www.npmjs.com/package/commander | runtime; no EOL published locally; Dependabot tracks releases |
| cookie | 2.0.2 | MIT | https://www.npmjs.com/package/cookie | dev-only; no EOL published locally; Dependabot tracks releases |
| cookie-es | 3.1.1 | MIT | https://www.npmjs.com/package/cookie-es | runtime; no EOL published locally; Dependabot tracks releases |
| cross-spawn | 7.1.2 | MIT | https://www.npmjs.com/package/cross-spawn | dev-only; no EOL published locally; Dependabot tracks releases |
| css.escape | 1.5.1 | MIT | https://www.npmjs.com/package/css.escape | dev-only; no EOL published locally; Dependabot tracks releases |
| csstype | 3.2.4 | MIT | https://www.npmjs.com/package/csstype | runtime; no EOL published locally; Dependabot tracks releases |
| d3-array | 3.2.4 | ISC | https://www.npmjs.com/package/d3-array | runtime; no EOL published locally; Dependabot tracks releases |
| d3-array | 3.2.5 | ISC | https://www.npmjs.com/package/d3-array | runtime; no EOL published locally; Dependabot tracks releases |
| d3-color | 3.1.1 | ISC | https://www.npmjs.com/package/d3-color | runtime; no EOL published locally; Dependabot tracks releases |
| d3-delaunay | 6.0.6 | ISC | https://www.npmjs.com/package/d3-delaunay | runtime; no EOL published locally; Dependabot tracks releases |
| d3-dispatch | 3.0.2 | ISC | https://www.npmjs.com/package/d3-dispatch | runtime; no EOL published locally; Dependabot tracks releases |
| d3-dsv | 3.0.2 | ISC | https://www.npmjs.com/package/d3-dsv | runtime; no EOL published locally; Dependabot tracks releases |
| d3-ease | 3.0.2 | BSD-3-Clause | https://www.npmjs.com/package/d3-ease | runtime; no EOL published locally; Dependabot tracks releases |
| d3-force | 3.0.1 | ISC | https://www.npmjs.com/package/d3-force | runtime; no EOL published locally; Dependabot tracks releases |
| d3-format | 3.1.3 | ISC | https://www.npmjs.com/package/d3-format | runtime; no EOL published locally; Dependabot tracks releases |
| d3-geo | 3.1.2 | ISC | https://www.npmjs.com/package/d3-geo | runtime; no EOL published locally; Dependabot tracks releases |
| d3-geo-projection | 4.0.1 | ISC | https://www.npmjs.com/package/d3-geo-projection | runtime; no EOL published locally; Dependabot tracks releases |
| d3-hierarchy | 3.1.3 | ISC | https://www.npmjs.com/package/d3-hierarchy | runtime; no EOL published locally; Dependabot tracks releases |
| d3-interpolate | 3.0.2 | ISC | https://www.npmjs.com/package/d3-interpolate | runtime; no EOL published locally; Dependabot tracks releases |
| d3-path | 3.1.1 | ISC | https://www.npmjs.com/package/d3-path | runtime; no EOL published locally; Dependabot tracks releases |
| d3-quadtree | 3.0.2 | ISC | https://www.npmjs.com/package/d3-quadtree | runtime; no EOL published locally; Dependabot tracks releases |
| d3-scale | 4.0.3 | ISC | https://www.npmjs.com/package/d3-scale | runtime; no EOL published locally; Dependabot tracks releases |
| d3-scale-chromatic | 3.1.1 | ISC | https://www.npmjs.com/package/d3-scale-chromatic | runtime; no EOL published locally; Dependabot tracks releases |
| d3-shape | 3.2.1 | ISC | https://www.npmjs.com/package/d3-shape | runtime; no EOL published locally; Dependabot tracks releases |
| d3-time | 3.1.1 | ISC | https://www.npmjs.com/package/d3-time | runtime; no EOL published locally; Dependabot tracks releases |
| d3-time-format | 4.1.1 | ISC | https://www.npmjs.com/package/d3-time-format | runtime; no EOL published locally; Dependabot tracks releases |
| d3-timer | 3.0.2 | ISC | https://www.npmjs.com/package/d3-timer | runtime; no EOL published locally; Dependabot tracks releases |
| data-urls | 8.0.0 | MIT | https://www.npmjs.com/package/data-urls | dev-only; no EOL published locally; Dependabot tracks releases |
| debug | 4.4.3 | MIT | https://www.npmjs.com/package/debug | dev-only; no EOL published locally; Dependabot tracks releases |
| decimal.js | 10.6.0 | MIT | https://www.npmjs.com/package/decimal.js | dev-only; no EOL published locally; Dependabot tracks releases |
| deep-is | 0.1.4 | MIT | https://www.npmjs.com/package/deep-is | dev-only; 0.x: minor releases may break; no support window recorded |
| delaunator | 5.1.0 | ISC | https://www.npmjs.com/package/delaunator | runtime; no EOL published locally; Dependabot tracks releases |
| dequal | 2.0.3 | MIT | https://www.npmjs.com/package/dequal | dev-only; no EOL published locally; Dependabot tracks releases |
| detect-libc | 2.1.2 | Apache-2.0 | https://www.npmjs.com/package/detect-libc | dev-only; no EOL published locally; Dependabot tracks releases |
| dom-accessibility-api | 0.5.16 | MIT | https://www.npmjs.com/package/dom-accessibility-api | dev-only; 0.x: minor releases may break; no support window recorded |
| dom-accessibility-api | 0.6.3 | MIT | https://www.npmjs.com/package/dom-accessibility-api | dev-only; 0.x: minor releases may break; no support window recorded |
| embla-carousel | 8.6.0 | MIT | https://www.npmjs.com/package/embla-carousel | runtime; no EOL published locally; Dependabot tracks releases |
| embla-carousel-autoplay | 8.6.0 | MIT | https://www.npmjs.com/package/embla-carousel-autoplay | runtime; no EOL published locally; Dependabot tracks releases |
| embla-carousel-fade | 8.6.0 | MIT | https://www.npmjs.com/package/embla-carousel-fade | runtime; no EOL published locally; Dependabot tracks releases |
| emoji-regex | 10.6.0 | MIT | https://www.npmjs.com/package/emoji-regex | runtime; no EOL published locally; Dependabot tracks releases |
| entities | 9.0.0 | BSD-2-Clause | https://www.npmjs.com/package/entities | dev-only; no EOL published locally; Dependabot tracks releases |
| es-module-lexer | 2.3.2 | MIT | https://www.npmjs.com/package/es-module-lexer | dev-only; no EOL published locally; Dependabot tracks releases |
| escalade | 3.2.0 | MIT | https://www.npmjs.com/package/escalade | runtime; no EOL published locally; Dependabot tracks releases |
| escape-string-regexp | 4.0.0 | MIT | https://www.npmjs.com/package/escape-string-regexp | dev-only; no EOL published locally; Dependabot tracks releases |
| eslint | 10.17.0 | MIT | https://www.npmjs.com/package/eslint | dev-only; no EOL published locally; Dependabot tracks releases |
| eslint-scope | 9.1.3 | BSD-2-Clause | https://www.npmjs.com/package/eslint-scope | dev-only; no EOL published locally; Dependabot tracks releases |
| eslint-visitor-keys | 3.4.3 | Apache-2.0 | https://www.npmjs.com/package/eslint-visitor-keys | dev-only; no EOL published locally; Dependabot tracks releases |
| eslint-visitor-keys | 5.0.1 | Apache-2.0 | https://www.npmjs.com/package/eslint-visitor-keys | dev-only; no EOL published locally; Dependabot tracks releases |
| espree | 11.2.0 | BSD-2-Clause | https://www.npmjs.com/package/espree | dev-only; no EOL published locally; Dependabot tracks releases |
| esquery | 1.7.0 | BSD-3-Clause | https://www.npmjs.com/package/esquery | dev-only; no EOL published locally; Dependabot tracks releases |
| estraverse | 5.3.0 | BSD-2-Clause | https://www.npmjs.com/package/estraverse | dev-only; no EOL published locally; Dependabot tracks releases |
| estree-walker | 3.0.3 | MIT | https://www.npmjs.com/package/estree-walker | dev-only; no EOL published locally; Dependabot tracks releases |
| esutils | 2.0.3 | BSD-2-Clause | https://www.npmjs.com/package/esutils | dev-only; no EOL published locally; Dependabot tracks releases |
| events | 3.3.0 | MIT | https://www.npmjs.com/package/events | runtime; no EOL published locally; Dependabot tracks releases |
| expect-type | 1.4.0 | Apache-2.0 | https://www.npmjs.com/package/expect-type | dev-only; no EOL published locally; Dependabot tracks releases |
| fast-deep-equal | 3.1.3 | MIT | https://www.npmjs.com/package/fast-deep-equal | runtime; no EOL published locally; Dependabot tracks releases |
| fast-json-stable-stringify | 2.1.0 | MIT | https://www.npmjs.com/package/fast-json-stable-stringify | dev-only; no EOL published locally; Dependabot tracks releases |
| fast-levenshtein | 2.0.6 | MIT | https://www.npmjs.com/package/fast-levenshtein | dev-only; no EOL published locally; Dependabot tracks releases |
| fast-string-truncated-width | 3.0.3 | MIT | https://www.npmjs.com/package/fast-string-truncated-width | dev-only; no EOL published locally; Dependabot tracks releases |
| fast-string-width | 3.0.2 | MIT | https://www.npmjs.com/package/fast-string-width | dev-only; no EOL published locally; Dependabot tracks releases |
| fast-uri | 3.1.9 | BSD-3-Clause | https://www.npmjs.com/package/fast-uri | runtime; no EOL published locally; Dependabot tracks releases |
| fast-wrap-ansi | 0.2.2 | MIT | https://www.npmjs.com/package/fast-wrap-ansi | dev-only; 0.x: minor releases may break; no support window recorded |
| fdir | 6.5.0 | MIT | https://www.npmjs.com/package/fdir | dev-only; no EOL published locally; Dependabot tracks releases |
| file-entry-cache | 11.1.5 | MIT | https://www.npmjs.com/package/file-entry-cache | dev-only; no EOL published locally; Dependabot tracks releases |
| find-up | 5.0.0 | MIT | https://www.npmjs.com/package/find-up | dev-only; no EOL published locally; Dependabot tracks releases |
| flat-cache | 6.1.25 | MIT | https://www.npmjs.com/package/flat-cache | dev-only; no EOL published locally; Dependabot tracks releases |
| flatted | 3.6.1 | ISC | https://www.npmjs.com/package/flatted | dev-only; no EOL published locally; Dependabot tracks releases |
| fsevents | 2.3.3 | MIT | https://www.npmjs.com/package/fsevents | dev-only; no EOL published locally; Dependabot tracks releases |
| get-caller-file | 2.0.5 | ISC | https://www.npmjs.com/package/get-caller-file | runtime; no EOL published locally; Dependabot tracks releases |
| get-east-asian-width | 1.7.0 | MIT | https://www.npmjs.com/package/get-east-asian-width | runtime; no EOL published locally; Dependabot tracks releases |
| glob-parent | 6.0.2 | ISC | https://www.npmjs.com/package/glob-parent | dev-only; no EOL published locally; Dependabot tracks releases |
| graphology | 0.26.0 | MIT | https://www.npmjs.com/package/graphology | runtime; 0.x: minor releases may break; no support window recorded |
| graphology-types | 0.24.8 | MIT | https://www.npmjs.com/package/graphology-types | runtime; 0.x: minor releases may break; no support window recorded |
| graphology-utils | 2.5.2 | MIT | https://www.npmjs.com/package/graphology-utils | runtime; no EOL published locally; Dependabot tracks releases |
| graphql | 16.14.2 | MIT | https://www.npmjs.com/package/graphql | dev-only; no EOL published locally; Dependabot tracks releases |
| hashery | 1.5.1 | MIT | https://www.npmjs.com/package/hashery | dev-only; no EOL published locally; Dependabot tracks releases |
| hashery | 3.0.6 | MIT | https://www.npmjs.com/package/hashery | dev-only; no EOL published locally; Dependabot tracks releases |
| headers-polyfill | 5.0.1 | MIT | https://www.npmjs.com/package/headers-polyfill | dev-only; no EOL published locally; Dependabot tracks releases |
| hookified | 1.15.1 | MIT | https://www.npmjs.com/package/hookified | dev-only; no EOL published locally; Dependabot tracks releases |
| hookified | 3.3.0 | MIT | https://www.npmjs.com/package/hookified | dev-only; no EOL published locally; Dependabot tracks releases |
| html-encoding-sniffer | 7.0.0 | MIT | https://www.npmjs.com/package/html-encoding-sniffer | dev-only; no EOL published locally; Dependabot tracks releases |
| iconv-lite | 0.6.3 | MIT | https://www.npmjs.com/package/iconv-lite | runtime; 0.x: minor releases may break; no support window recorded |
| ignore | 5.3.2 | MIT | https://www.npmjs.com/package/ignore | dev-only; no EOL published locally; Dependabot tracks releases |
| ignore | 7.0.18 | MIT | https://www.npmjs.com/package/ignore | dev-only; no EOL published locally; Dependabot tracks releases |
| imurmurhash | 0.1.4 | MIT | https://www.npmjs.com/package/imurmurhash | dev-only; 0.x: minor releases may break; no support window recorded |
| indent-string | 4.0.0 | MIT | https://www.npmjs.com/package/indent-string | dev-only; no EOL published locally; Dependabot tracks releases |
| internmap | 2.0.3 | ISC | https://www.npmjs.com/package/internmap | runtime; no EOL published locally; Dependabot tracks releases |
| is-alphabetical | 2.0.1 | MIT | https://www.npmjs.com/package/is-alphabetical | dev-only; no EOL published locally; Dependabot tracks releases |
| is-alphanumerical | 2.0.1 | MIT | https://www.npmjs.com/package/is-alphanumerical | dev-only; no EOL published locally; Dependabot tracks releases |
| is-decimal | 2.0.1 | MIT | https://www.npmjs.com/package/is-decimal | dev-only; no EOL published locally; Dependabot tracks releases |
| is-extglob | 2.1.1 | MIT | https://www.npmjs.com/package/is-extglob | dev-only; no EOL published locally; Dependabot tracks releases |
| is-glob | 4.0.3 | MIT | https://www.npmjs.com/package/is-glob | dev-only; no EOL published locally; Dependabot tracks releases |
| is-node-process | 1.2.0 | MIT | https://www.npmjs.com/package/is-node-process | dev-only; no EOL published locally; Dependabot tracks releases |
| is-potential-custom-element-name | 1.0.1 | MIT | https://www.npmjs.com/package/is-potential-custom-element-name | dev-only; no EOL published locally; Dependabot tracks releases |
| isexe | 2.0.0 | ISC | https://www.npmjs.com/package/isexe | dev-only; no EOL published locally; Dependabot tracks releases |
| js-tokens | 4.0.0 | MIT | https://www.npmjs.com/package/js-tokens | dev-only; no EOL published locally; Dependabot tracks releases |
| js-yaml | 4.3.2 | MIT | https://www.npmjs.com/package/js-yaml | dev-only; no EOL published locally; Dependabot tracks releases |
| js-yaml | 5.4.3 | MIT | https://www.npmjs.com/package/js-yaml | dev-only; no EOL published locally; Dependabot tracks releases |
| jsdom | 31.3.0 | MIT | https://www.npmjs.com/package/jsdom | dev-only; no EOL published locally; Dependabot tracks releases |
| json-schema-to-typescript | 16.0.0 | MIT | https://www.npmjs.com/package/json-schema-to-typescript | dev-only; no EOL published locally; Dependabot tracks releases |
| json-schema-traverse | 0.4.1 | MIT | https://www.npmjs.com/package/json-schema-traverse | dev-only; 0.x: minor releases may break; no support window recorded |
| json-schema-traverse | 1.0.0 | MIT | https://www.npmjs.com/package/json-schema-traverse | runtime; no EOL published locally; Dependabot tracks releases |
| json-stable-stringify-without-jsonify | 1.0.1 | MIT | https://www.npmjs.com/package/json-stable-stringify-without-jsonify | dev-only; no EOL published locally; Dependabot tracks releases |
| json-stringify-pretty-compact | 4.0.0 | MIT | https://www.npmjs.com/package/json-stringify-pretty-compact | runtime; no EOL published locally; Dependabot tracks releases |
| jwt-decode | 4.0.0 | MIT | https://www.npmjs.com/package/jwt-decode | runtime; no EOL published locally; Dependabot tracks releases |
| keyborg | 3.498.0 | MIT | https://www.npmjs.com/package/keyborg | runtime; no EOL published locally; Dependabot tracks releases |
| keyv | 5.6.0 | MIT | https://www.npmjs.com/package/keyv | dev-only; no EOL published locally; Dependabot tracks releases |
| levn | 0.4.1 | MIT | https://www.npmjs.com/package/levn | dev-only; 0.x: minor releases may break; no support window recorded |
| lightningcss | 1.33.0 | MPL-2.0 | https://www.npmjs.com/package/lightningcss | dev-only; no EOL published locally; Dependabot tracks releases |
| lightningcss-android-arm64 | 1.33.0 | MPL-2.0 | https://www.npmjs.com/package/lightningcss-android-arm64 | dev-only; no EOL published locally; Dependabot tracks releases |
| lightningcss-darwin-arm64 | 1.33.0 | MPL-2.0 | https://www.npmjs.com/package/lightningcss-darwin-arm64 | dev-only; no EOL published locally; Dependabot tracks releases |
| lightningcss-darwin-x64 | 1.33.0 | MPL-2.0 | https://www.npmjs.com/package/lightningcss-darwin-x64 | dev-only; no EOL published locally; Dependabot tracks releases |
| lightningcss-freebsd-x64 | 1.33.0 | MPL-2.0 | https://www.npmjs.com/package/lightningcss-freebsd-x64 | dev-only; no EOL published locally; Dependabot tracks releases |
| lightningcss-linux-arm-gnueabihf | 1.33.0 | MPL-2.0 | https://www.npmjs.com/package/lightningcss-linux-arm-gnueabihf | dev-only; no EOL published locally; Dependabot tracks releases |
| lightningcss-linux-arm64-gnu | 1.33.0 | MPL-2.0 | https://www.npmjs.com/package/lightningcss-linux-arm64-gnu | dev-only; no EOL published locally; Dependabot tracks releases |
| lightningcss-linux-arm64-musl | 1.33.0 | MPL-2.0 | https://www.npmjs.com/package/lightningcss-linux-arm64-musl | dev-only; no EOL published locally; Dependabot tracks releases |
| lightningcss-linux-x64-gnu | 1.33.0 | MPL-2.0 | https://www.npmjs.com/package/lightningcss-linux-x64-gnu | dev-only; no EOL published locally; Dependabot tracks releases |
| lightningcss-linux-x64-musl | 1.33.0 | MPL-2.0 | https://www.npmjs.com/package/lightningcss-linux-x64-musl | dev-only; no EOL published locally; Dependabot tracks releases |
| lightningcss-win32-arm64-msvc | 1.33.0 | MPL-2.0 | https://www.npmjs.com/package/lightningcss-win32-arm64-msvc | dev-only; no EOL published locally; Dependabot tracks releases |
| lightningcss-win32-x64-msvc | 1.33.0 | MPL-2.0 | https://www.npmjs.com/package/lightningcss-win32-x64-msvc | dev-only; no EOL published locally; Dependabot tracks releases |
| locate-path | 6.0.0 | MIT | https://www.npmjs.com/package/locate-path | dev-only; no EOL published locally; Dependabot tracks releases |
| lodash | 4.18.1 | MIT | https://www.npmjs.com/package/lodash | dev-only; no EOL published locally; Dependabot tracks releases |
| lodash-es | 4.18.1 | MIT | https://www.npmjs.com/package/lodash-es | dev-only; no EOL published locally; Dependabot tracks releases |
| lru-cache | 11.6.2 | BlueOak-1.0.0 | https://www.npmjs.com/package/lru-cache | dev-only; no EOL published locally; Dependabot tracks releases |
| lz-string | 1.5.0 | MIT | https://www.npmjs.com/package/lz-string | dev-only; no EOL published locally; Dependabot tracks releases |
| magic-string | 1.4.5 | MIT | https://www.npmjs.com/package/magic-string | dev-only; no EOL published locally; Dependabot tracks releases |
| min-indent | 1.0.1 | MIT | https://www.npmjs.com/package/min-indent | dev-only; no EOL published locally; Dependabot tracks releases |
| minimatch | 11.0.18 | BlueOak-1.0.0 | https://www.npmjs.com/package/minimatch | dev-only; no EOL published locally; Dependabot tracks releases |
| minimist | 1.2.8 | MIT | https://www.npmjs.com/package/minimist | dev-only; no EOL published locally; Dependabot tracks releases |
| ms | 2.1.3 | MIT | https://www.npmjs.com/package/ms | dev-only; no EOL published locally; Dependabot tracks releases |
| msw | 3.0.11 | MIT | https://www.npmjs.com/package/msw | dev-only; no EOL published locally; Dependabot tracks releases |
| mute-stream | 3.0.0 | ISC | https://www.npmjs.com/package/mute-stream | dev-only; no EOL published locally; Dependabot tracks releases |
| nanoid | 3.3.20 | MIT | https://www.npmjs.com/package/nanoid | dev-only; no EOL published locally; Dependabot tracks releases |
| napi-windows-process-start-time | 0.1.0 | MIT | https://www.npmjs.com/package/napi-windows-process-start-time | dev-only; 0.x: minor releases may break; no support window recorded |
| natural-compare | 1.4.0 | MIT | https://www.npmjs.com/package/natural-compare | dev-only; no EOL published locally; Dependabot tracks releases |
| obug | 3.0.0 | MIT | https://www.npmjs.com/package/obug | dev-only; no EOL published locally; Dependabot tracks releases |
| oidc-client-ts | 3.5.0 | Apache-2.0 | https://www.npmjs.com/package/oidc-client-ts | runtime; no EOL published locally; Dependabot tracks releases |
| optionator | 0.9.4 | MIT | https://www.npmjs.com/package/optionator | dev-only; 0.x: minor releases may break; no support window recorded |
| outvariant | 1.4.3 | MIT | https://www.npmjs.com/package/outvariant | dev-only; no EOL published locally; Dependabot tracks releases |
| p-limit | 3.1.0 | MIT | https://www.npmjs.com/package/p-limit | dev-only; no EOL published locally; Dependabot tracks releases |
| p-locate | 5.0.0 | MIT | https://www.npmjs.com/package/p-locate | dev-only; no EOL published locally; Dependabot tracks releases |
| parse5 | 8.1.1 | MIT | https://www.npmjs.com/package/parse5 | dev-only; no EOL published locally; Dependabot tracks releases |
| parse5-parser-stream | 8.1.1 | MIT | https://www.npmjs.com/package/parse5-parser-stream | dev-only; no EOL published locally; Dependabot tracks releases |
| path-exists | 4.0.0 | MIT | https://www.npmjs.com/package/path-exists | dev-only; no EOL published locally; Dependabot tracks releases |
| path-key | 3.1.1 | MIT | https://www.npmjs.com/package/path-key | dev-only; no EOL published locally; Dependabot tracks releases |
| picocolors | 1.1.1 | ISC | https://www.npmjs.com/package/picocolors | dev-only; no EOL published locally; Dependabot tracks releases |
| picomatch | 4.0.7 | MIT | https://www.npmjs.com/package/picomatch | dev-only; no EOL published locally; Dependabot tracks releases |
| playwright | 1.66.0 | Apache-2.0 | https://www.npmjs.com/package/playwright | dev-only; no EOL published locally; Dependabot tracks releases |
| playwright-core | 1.66.0 | Apache-2.0 | https://www.npmjs.com/package/playwright-core | dev-only; no EOL published locally; Dependabot tracks releases |
| postcss | 8.5.35 | MIT | https://www.npmjs.com/package/postcss | dev-only; no EOL published locally; Dependabot tracks releases |
| prelude-ls | 1.2.1 | MIT | https://www.npmjs.com/package/prelude-ls | dev-only; no EOL published locally; Dependabot tracks releases |
| prettier | 3.10.3 | MIT | https://www.npmjs.com/package/prettier | dev-only; no EOL published locally; Dependabot tracks releases |
| pretty-format | 27.5.1 | MIT | https://www.npmjs.com/package/pretty-format | dev-only; no EOL published locally; Dependabot tracks releases |
| punycode | 2.3.1 | MIT | https://www.npmjs.com/package/punycode | dev-only; no EOL published locally; Dependabot tracks releases |
| qified | 0.13.4 | MIT | https://www.npmjs.com/package/qified | dev-only; 0.x: minor releases may break; no support window recorded |
| react | 19.3.1 | MIT | https://www.npmjs.com/package/react | runtime; no EOL published locally; Dependabot tracks releases |
| react-dom | 19.3.1 | MIT | https://www.npmjs.com/package/react-dom | runtime; no EOL published locally; Dependabot tracks releases |
| react-is | 17.0.2 | MIT | https://www.npmjs.com/package/react-is | dev-only; no EOL published locally; Dependabot tracks releases |
| react-router | 8.5.5 | MIT | https://www.npmjs.com/package/react-router | runtime; no EOL published locally; Dependabot tracks releases |
| redent | 3.0.0 | MIT | https://www.npmjs.com/package/redent | dev-only; no EOL published locally; Dependabot tracks releases |
| require-from-string | 2.0.2 | MIT | https://www.npmjs.com/package/require-from-string | runtime; no EOL published locally; Dependabot tracks releases |
| rettime | 0.11.13 | MIT | https://www.npmjs.com/package/rettime | dev-only; 0.x: minor releases may break; no support window recorded |
| robust-predicates | 3.0.3 | Unlicense | https://www.npmjs.com/package/robust-predicates | runtime; no EOL published locally; Dependabot tracks releases |
| rolldown | 1.4.0 | MIT | https://www.npmjs.com/package/rolldown | dev-only; no EOL published locally; Dependabot tracks releases |
| rtl-css-js | 1.16.1 | MIT | https://www.npmjs.com/package/rtl-css-js | runtime; no EOL published locally; Dependabot tracks releases |
| rw | 1.3.3 | BSD-3-Clause | https://www.npmjs.com/package/rw | runtime; no EOL published locally; Dependabot tracks releases |
| safer-buffer | 2.1.2 | MIT | https://www.npmjs.com/package/safer-buffer | runtime; no EOL published locally; Dependabot tracks releases |
| saxes | 6.0.0 | ISC | https://www.npmjs.com/package/saxes | dev-only; no EOL published locally; Dependabot tracks releases |
| scheduler | 0.28.0 | MIT | https://www.npmjs.com/package/scheduler | runtime; 0.x: minor releases may break; no support window recorded |
| semver | 7.8.6 | ISC | https://www.npmjs.com/package/semver | dev-only; no EOL published locally; Dependabot tracks releases |
| set-cookie-parser | 3.1.3 | MIT | https://www.npmjs.com/package/set-cookie-parser | dev-only; no EOL published locally; Dependabot tracks releases |
| shebang-command | 2.0.0 | MIT | https://www.npmjs.com/package/shebang-command | dev-only; no EOL published locally; Dependabot tracks releases |
| shebang-regex | 3.0.0 | MIT | https://www.npmjs.com/package/shebang-regex | dev-only; no EOL published locally; Dependabot tracks releases |
| sigma | 4.1.1 | MIT | https://www.npmjs.com/package/sigma | runtime; no EOL published locally; Dependabot tracks releases |
| signal-exit | 4.1.0 | ISC | https://www.npmjs.com/package/signal-exit | dev-only; no EOL published locally; Dependabot tracks releases |
| source-map-js | 1.3.0 | BSD-3-Clause | https://www.npmjs.com/package/source-map-js | dev-only; no EOL published locally; Dependabot tracks releases |
| std-env | 4.3.0 | MIT | https://www.npmjs.com/package/std-env | dev-only; no EOL published locally; Dependabot tracks releases |
| string-width | 7.2.0 | MIT | https://www.npmjs.com/package/string-width | runtime; no EOL published locally; Dependabot tracks releases |
| string-width | 8.3.0 | MIT | https://www.npmjs.com/package/string-width | runtime; no EOL published locally; Dependabot tracks releases |
| strip-ansi | 7.2.0 | MIT | https://www.npmjs.com/package/strip-ansi | runtime; no EOL published locally; Dependabot tracks releases |
| strip-indent | 3.0.0 | MIT | https://www.npmjs.com/package/strip-indent | dev-only; no EOL published locally; Dependabot tracks releases |
| stylis | 4.4.0 | MIT | https://www.npmjs.com/package/stylis | runtime; no EOL published locally; Dependabot tracks releases |
| tabster | 8.8.1 | MIT | https://www.npmjs.com/package/tabster | runtime; no EOL published locally; Dependabot tracks releases |
| tagged-tag | 1.0.0 | MIT | https://www.npmjs.com/package/tagged-tag | dev-only; no EOL published locally; Dependabot tracks releases |
| tinybench | 6.2.5 | MIT | https://www.npmjs.com/package/tinybench | dev-only; no EOL published locally; Dependabot tracks releases |
| tinyexec | 1.4.0 | MIT | https://www.npmjs.com/package/tinyexec | dev-only; no EOL published locally; Dependabot tracks releases |
| tinyglobby | 0.2.17 | MIT | https://www.npmjs.com/package/tinyglobby | dev-only; 0.x: minor releases may break; no support window recorded |
| tldts | 7.4.18 | MIT | https://www.npmjs.com/package/tldts | dev-only; no EOL published locally; Dependabot tracks releases |
| tldts-core | 7.4.18 | MIT | https://www.npmjs.com/package/tldts-core | dev-only; no EOL published locally; Dependabot tracks releases |
| topojson-client | 3.1.0 | ISC | https://www.npmjs.com/package/topojson-client | runtime; no EOL published locally; Dependabot tracks releases |
| tough-cookie | 6.1.1 | BSD-3-Clause | https://www.npmjs.com/package/tough-cookie | dev-only; no EOL published locally; Dependabot tracks releases |
| tr46 | 7.0.0 | MIT | https://www.npmjs.com/package/tr46 | dev-only; no EOL published locally; Dependabot tracks releases |
| ts-api-utils | 2.5.0 | MIT | https://www.npmjs.com/package/ts-api-utils | dev-only; no EOL published locally; Dependabot tracks releases |
| tslib | 2.8.1 | 0BSD | https://www.npmjs.com/package/tslib | runtime; no EOL published locally; Dependabot tracks releases |
| tslib | 2.9.1 | 0BSD | https://www.npmjs.com/package/tslib | runtime; no EOL published locally; Dependabot tracks releases |
| type-check | 0.4.0 | MIT | https://www.npmjs.com/package/type-check | dev-only; 0.x: minor releases may break; no support window recorded |
| type-fest | 5.10.0 | (MIT OR CC0-1.0) | https://www.npmjs.com/package/type-fest | dev-only; no EOL published locally; Dependabot tracks releases |
| typescript | 6.0.3 | Apache-2.0 | https://www.npmjs.com/package/typescript | dev-only; pinned 6.0.x; TS 7 incompatible with typescript-eslint (ADR-0002) |
| typescript-eslint | 8.76.0 | MIT | https://www.npmjs.com/package/typescript-eslint | dev-only; no EOL published locally; Dependabot tracks releases |
| undici | 8.14.1 | MIT | https://www.npmjs.com/package/undici | dev-only; no EOL published locally; Dependabot tracks releases |
| undici-types | 8.9.0 | MIT | https://www.npmjs.com/package/undici-types | dev-only; no EOL published locally; Dependabot tracks releases |
| until-async | 3.0.3 | MIT | https://www.npmjs.com/package/until-async | dev-only; no EOL published locally; Dependabot tracks releases |
| uri-js | 4.4.1 | BSD-2-Clause | https://www.npmjs.com/package/uri-js | dev-only; no EOL published locally; Dependabot tracks releases |
| use-sync-external-store | 1.7.0 | MIT | https://www.npmjs.com/package/use-sync-external-store | runtime; no EOL published locally; Dependabot tracks releases |
| vega | 6.4.3 | BSD-3-Clause | https://www.npmjs.com/package/vega | runtime; no EOL published locally; Dependabot tracks releases |
| vega-canvas | 2.0.0 | BSD-3-Clause | https://www.npmjs.com/package/vega-canvas | runtime; no EOL published locally; Dependabot tracks releases |
| vega-crossfilter | 5.1.5 | BSD-3-Clause | https://www.npmjs.com/package/vega-crossfilter | runtime; no EOL published locally; Dependabot tracks releases |
| vega-dataflow | 6.1.5 | BSD-3-Clause | https://www.npmjs.com/package/vega-dataflow | runtime; no EOL published locally; Dependabot tracks releases |
| vega-encode | 5.2.3 | BSD-3-Clause | https://www.npmjs.com/package/vega-encode | runtime; no EOL published locally; Dependabot tracks releases |
| vega-event-selector | 4.0.0 | BSD-3-Clause | https://www.npmjs.com/package/vega-event-selector | runtime; no EOL published locally; Dependabot tracks releases |
| vega-expression | 6.2.2 | BSD-3-Clause | https://www.npmjs.com/package/vega-expression | runtime; no EOL published locally; Dependabot tracks releases |
| vega-expression | 6.2.3 | BSD-3-Clause | https://www.npmjs.com/package/vega-expression | runtime; no EOL published locally; Dependabot tracks releases |
| vega-force | 5.1.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-force | runtime; no EOL published locally; Dependabot tracks releases |
| vega-format | 2.1.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-format | runtime; no EOL published locally; Dependabot tracks releases |
| vega-functions | 6.2.3 | BSD-3-Clause | https://www.npmjs.com/package/vega-functions | runtime; no EOL published locally; Dependabot tracks releases |
| vega-geo | 5.1.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-geo | runtime; no EOL published locally; Dependabot tracks releases |
| vega-hierarchy | 5.1.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-hierarchy | runtime; no EOL published locally; Dependabot tracks releases |
| vega-interpreter | 2.3.3 | BSD-3-Clause | https://www.npmjs.com/package/vega-interpreter | runtime; no EOL published locally; Dependabot tracks releases |
| vega-label | 2.1.5 | BSD-3-Clause | https://www.npmjs.com/package/vega-label | runtime; no EOL published locally; Dependabot tracks releases |
| vega-lite | 6.5.0 | BSD-3-Clause | https://www.npmjs.com/package/vega-lite | runtime; no EOL published locally; Dependabot tracks releases |
| vega-loader | 5.1.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-loader | runtime; no EOL published locally; Dependabot tracks releases |
| vega-parser | 7.1.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-parser | runtime; no EOL published locally; Dependabot tracks releases |
| vega-projection | 2.1.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-projection | runtime; no EOL published locally; Dependabot tracks releases |
| vega-regression | 2.1.5 | BSD-3-Clause | https://www.npmjs.com/package/vega-regression | runtime; no EOL published locally; Dependabot tracks releases |
| vega-runtime | 7.1.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-runtime | runtime; no EOL published locally; Dependabot tracks releases |
| vega-scale | 8.1.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-scale | runtime; no EOL published locally; Dependabot tracks releases |
| vega-scenegraph | 5.3.2 | BSD-3-Clause | https://www.npmjs.com/package/vega-scenegraph | runtime; no EOL published locally; Dependabot tracks releases |
| vega-selections | 6.1.6 | BSD-3-Clause | https://www.npmjs.com/package/vega-selections | runtime; no EOL published locally; Dependabot tracks releases |
| vega-statistics | 2.0.1 | BSD-3-Clause | https://www.npmjs.com/package/vega-statistics | runtime; no EOL published locally; Dependabot tracks releases |
| vega-time | 3.3.2 | BSD-3-Clause | https://www.npmjs.com/package/vega-time | runtime; no EOL published locally; Dependabot tracks releases |
| vega-transforms | 5.2.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-transforms | runtime; no EOL published locally; Dependabot tracks releases |
| vega-typings | 2.3.2 | BSD-3-Clause | https://www.npmjs.com/package/vega-typings | runtime; no EOL published locally; Dependabot tracks releases |
| vega-util | 2.1.3 | BSD-3-Clause | https://www.npmjs.com/package/vega-util | runtime; no EOL published locally; Dependabot tracks releases |
| vega-util | 2.1.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-util | runtime; no EOL published locally; Dependabot tracks releases |
| vega-view | 6.2.2 | BSD-3-Clause | https://www.npmjs.com/package/vega-view | runtime; no EOL published locally; Dependabot tracks releases |
| vega-view-transforms | 5.2.3 | BSD-3-Clause | https://www.npmjs.com/package/vega-view-transforms | runtime; no EOL published locally; Dependabot tracks releases |
| vega-voronoi | 5.1.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-voronoi | runtime; no EOL published locally; Dependabot tracks releases |
| vega-wordcloud | 5.1.4 | BSD-3-Clause | https://www.npmjs.com/package/vega-wordcloud | runtime; no EOL published locally; Dependabot tracks releases |
| vite | 8.4.3 | MIT | https://www.npmjs.com/package/vite | dev-only; no EOL published locally; Dependabot tracks releases |
| vitest | 5.1.2 | MIT | https://www.npmjs.com/package/vitest | dev-only; no EOL published locally; Dependabot tracks releases |
| vitest-axe | 0.1.0 | MIT | https://www.npmjs.com/package/vitest-axe | dev-only; 0.x: minor releases may break; no support window recorded |
| w3c-xmlserializer | 6.0.0 | MIT | https://www.npmjs.com/package/w3c-xmlserializer | dev-only; no EOL published locally; Dependabot tracks releases |
| webidl-conversions | 8.0.1 | BSD-2-Clause | https://www.npmjs.com/package/webidl-conversions | dev-only; no EOL published locally; Dependabot tracks releases |
| whatwg-mimetype | 5.0.0 | MIT | https://www.npmjs.com/package/whatwg-mimetype | dev-only; no EOL published locally; Dependabot tracks releases |
| whatwg-url | 17.3.2 | MIT | https://www.npmjs.com/package/whatwg-url | dev-only; no EOL published locally; Dependabot tracks releases |
| which | 2.0.2 | ISC | https://www.npmjs.com/package/which | dev-only; no EOL published locally; Dependabot tracks releases |
| why-is-node-running | 3.2.1 | MIT | https://www.npmjs.com/package/why-is-node-running | dev-only; no EOL published locally; Dependabot tracks releases |
| word-wrap | 1.2.5 | MIT | https://www.npmjs.com/package/word-wrap | dev-only; no EOL published locally; Dependabot tracks releases |
| wrap-ansi | 9.0.2 | MIT | https://www.npmjs.com/package/wrap-ansi | runtime; no EOL published locally; Dependabot tracks releases |
| xml-name-validator | 5.0.0 | Apache-2.0 | https://www.npmjs.com/package/xml-name-validator | dev-only; no EOL published locally; Dependabot tracks releases |
| xmlchars | 2.2.0 | MIT | https://www.npmjs.com/package/xmlchars | dev-only; no EOL published locally; Dependabot tracks releases |
| y18n | 5.0.8 | ISC | https://www.npmjs.com/package/y18n | runtime; no EOL published locally; Dependabot tracks releases |
| yargs | 18.2.0 | MIT | https://www.npmjs.com/package/yargs | runtime; no EOL published locally; Dependabot tracks releases |
| yargs-parser | 22.0.0 | ISC | https://www.npmjs.com/package/yargs-parser | runtime; no EOL published locally; Dependabot tracks releases |
| yocto-queue | 0.1.0 | MIT | https://www.npmjs.com/package/yocto-queue | dev-only; 0.x: minor releases may break; no support window recorded |
| zustand | 5.1.0 | MIT | https://www.npmjs.com/package/zustand | runtime; no EOL published locally; Dependabot tracks releases |

<!-- END licences-register -->

### Appendix B: runtime tooling that is not a lockfile dependency

| Component | Pin | Licence | Source | Note |
|---|---|---|---|---|
| Cosmos DB vNext emulator image | `mcr.microsoft.com/cosmosdb/linux/azure-cosmos-emulator:vnext-latest` | Microsoft EULA | https://learn.microsoft.com/azure/cosmos-db/emulator-linux | EULA image, local development only; pulled by `docker compose`, never redistributed or deployed |
| Event Hubs emulator image | `mcr.microsoft.com/azure-messaging/eventhubs-emulator:latest` | Microsoft EULA (`ACCEPT_EULA=Y`) | https://learn.microsoft.com/azure/event-hubs/overview-emulator | EULA image, local development only; `ACCEPT_EULA=Y` is the operator's acceptance |
| Azurite image | `mcr.microsoft.com/azure-storage/azurite:latest` | MIT | https://learn.microsoft.com/azure/storage/common/storage-use-azurite | required by the Event Hubs emulator |
| OpenTelemetry Collector contrib image | `otel/opentelemetry-collector-contrib:0.165.0` | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-collector-contrib | opt-in `otel` compose profile only (PRP-09 round 2 item 10, observed 2026-11-13); local development, never redistributed or deployed |
| locust | 2.47.0 (`tests/load/profiles/requirements.txt`, run through `uv run --isolated --no-project --with-requirements`) | MIT | https://pypi.org/project/locust/ | not in `uv.lock` or `pyproject.toml` (PRP-21 round 2): importing it gevent-monkeypatches the process, so it runs only as an isolated subprocess; load profiles only, never a runtime dependency; k6 rejected (AGPL-3.0) |
| @mermaid-js/mermaid-cli | 12.0.0 (`scripts/render_mermaid.py`, run through `pnpm dlx`) | MIT | https://www.npmjs.com/package/@mermaid-js/mermaid-cli | not in `pnpm-lock.yaml` (fetched at run time); renders the `docs/ARCHITECTURE.md` diagrams |
| Chromium (headless) | whatever puppeteer downloads for mermaid-cli 12.0.0 | BSD-3-Clause (Chromium project; bundled third-party components carry their own licences) | https://www.chromium.org/chromium-projects/ | downloaded by puppeteer on the rendering machine; not committed or redistributed. Not verified from local metadata: confirm before any redistribution |

No Fabric, Synapse or Databricks component is a dependency of this repository.
