# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/). The release process is in `docs/release/release-process.md`.

## [Unreleased]

## [0.1.0-rc.16] - 2026-12-26

Fix from the hosted rc.15 check: assistant questions that failed when the model was rate limited. No contract schema, Cosmos container or migration changed since 0.1.0-rc.15.

### Fixed
- The assistant waits and tries again when its model is rate limited, for up to 30 seconds per question, where it used to fail at once (issue #718).
- The assistant sends much smaller tool definitions to its model, so each question uses fewer tokens (issue #718).


## [0.1.0-rc.15] - 2026-12-25

Fixes from the hosted rc.14 check: assistant answers with a wrong citation, the "Stale" label on catalog sources, and the data lag display. No contract schema, Cosmos container or migration changed since 0.1.0-rc.14.

### Fixed
- The assistant also asks the model once more when an answer cites a record that no tool returned. An answer that is still wrongly cited is withheld as before (#709).
- Assistant sources from the catalog no longer say "Stale" because a record has not changed for a day. They show when the record last changed (#709).
- The dashboards and the reconciliation page show data lag as "8 h 17 min", not as raw seconds (#709).


## [0.1.0-rc.14] - 2026-12-24

Fixes from the hosted rc.13 check: actions submitted while the API starts, assistant answers without citations, and duration rounding. No contract schema, Cosmos container or migration changed since 0.1.0-rc.13.

### Fixed
- `/readyz` stays not ready until the API's startup hooks finish, and an action handled before its write connector is registered gets a retryable 503 `startup_pending`. It was stored as advisory for good (#706).
- The assistant asks the model once more when an answer built on tool results cites nothing. An answer that is still uncited is withheld as before (#709).
- Durations between 1 and 60 seconds show one decimal, and longer ones round to the nearest second. A 3,990 ms latency reads "4.0s", not "3s" (#710).


## [0.1.0-rc.13] - 2026-12-23

Fixes from the hosted rc.12 check: connector start-up, the assistant's catalog search, and the cost and latency pages, plus folder reading for the billing export connector. No contract schema, Cosmos container or migration changed since 0.1.0-rc.12.

### Added
- Billing export: `export_folder` setting that reads the newest closed month from a Cost Management export folder, as an alternative to `manifest_blob`. Only files written at least five full days after the month ends are used, so late charges are included.
- Billing export: optional `meter_categories` setting that stores only the listed meter categories and counts the rest.

### Fixed
- Copilot: the `search_catalog` description now says that `entity` selects the type returned, lists the catalog types and no longer shows an agent example. A small model asked about model deployments could search for agents and report one agent as the only deployment.
- Billing export: nothing is stored from an incomplete export. Before, a day could keep a partial amount because the first amount stored for a day is never replaced.
- Dashboards: estimated cost that rests on a synthetic price list now says so on the cost dashboard and the home cards.
- Dashboards: latency headline cards show the newest day's (or hour's) value with its date instead of "No data yet".
- Dashboards: calls without a price are described as such, with a link to Pricing for administrators, instead of a second "No data yet" spend card in currency XXX.
- Workers: a connector config store that cannot be read at start is retried instead of being treated as empty. A connector with no environment settings now restarts until the store answers, where it used to stay `not_configured` until someone restarted the process.


## [0.1.0-rc.12] - 2026-12-23

Fixes from the hosted rc.11 check: the assistant, the empty latency and model pages, and the storage deploy failure. No contract schema, Cosmos container or migration changed since 0.1.0-rc.11.

### Added
- The Azure Monitor connector can read model calls from the Foundry request log (model, tokens, duration, HTTP status) with `read_foundry_requests=true`. It is off by default because an application that also sends GenAI spans would be counted twice (issue 540).

### Fixed
- The assistant no longer ends a turn as denied when the model puts a tool's own query fields at the wrong level: it is told what the tool accepts and may try again within the turn budget. Invented arguments and scope, permission, policy and raw-query refusals still end the turn (issue 511).
- The log line for a refused assistant tool call names the tool, the reason and the argument names, never values (issue 511).
- Deployments without customer-managed keys failed on the storage account with `UnknownEncryptionKeySource`; the storage, Event Hubs and AI Search templates now leave the key property out when no key is set (PRP-83).


## [0.1.0-rc.11] - 2026-12-23

Governance enforcement, connectors, compliance records and alerting: the PRPs merged since 0.1.0-rc.10. Live gates listed as OPEN in the entries below have not run.

Contract schemas changed since 0.1.0-rc.10: `admin/v1/common`, `admin/v1/credential-reference`, `deployment/v1/capability-matrix-entry`, `deployment/v1/deployment-manifest` and `notifications/v1/notification-channel`.

Migration ids per target: no new migration on any target. Cosmos gains nine containers: `ai_systems`, `alert_rules`, `attestation_campaigns`, `attestations`, `impact_assessments`, `incidents`, `product_usage`, `risk_determinations` and `safety_evaluation_records`.

### Added
- Action kind `gateway_policy_apply` on the APIM write connector: a published `model_allow_list` policy in enforce mode compiles to one `ns-gov-*` policy fragment (403 for a deployment not on the allowed list) included in NeuroSphere-owned `ns-grant-*` product policies, canary first, then all, each its own approved intent; remove restores the product policies (PRP-112).
- Routes under `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings` to list gateway bindings, draft apply and remove, record a verified result and check for drift, and the `/governance/enforcement` page (PRP-112).
- `scripts/gates/g17_apim_enforce_live.py` for the live G17 enforcement step; it has not run and the step stays OPEN (PRP-112).
- A governance policy decision before every copilot tool call, every NeuroSphere MCP server tool call and every outbound call to a registered external MCP server: `audit` bindings let the call run and write a `govpolicy.decide` would-deny record, `enforce` bindings refuse it with `forbidden` `policy_denied` before the handler or the connection runs (PRP-113).
- Component `tool_guard` and setting `NS_TOOL_GUARD_ENABLED` (default true; `false` removes the hook and logs a startup warning) (PRP-113).
- Routes `GET /api/v1/governance/enforcement/tools/domains/{domain}/bindings` and `.../decisions/summary`, and tool, MCP-server and MCP-client rows on the `/governance/enforcement` page with the statement "blocks NeuroSphere's own tool calls only" (PRP-113).
- Route `POST /api/v1/governance/decide`: a registered producer asks, for one of its own catalog agents, whether a model call, tool use or data access matches a published policy at the `sdk` point, and gets `allow`, `deny` or `audit` with policy and rule ids only (PRP-114).
- Route `GET /api/v1/governance/decide/status` (`govpolicy.read` on the customer-control domain): per-producer decision counters, including fail-open answers reported by guards (PRP-114).
- `neurosphere_agent.guard` in the Python agent SDK: `check_model`, `check_tool`, `check_data_access`, `require_allowed` and `guard_stats`, with a bounded answer cache and a failure mode (`fail_open` by default, `fail_closed` by option or `NS_AGENT_GUARD_FAILURE_MODE`). The guard is advice, not a security boundary (PRP-114).
- Component `governance_decide` and setting `NS_GOVERNANCE_DECIDE_ENABLED` (default true) (PRP-114).
- Budget evaluation against the cost ledger (`neurosphere_core.finops.budget_eval`): spend to date, percent, crossed thresholds, coverage, a labelled run-rate projection, and `not_evaluable` or `no_data` states instead of zero (PRP-115).
- Worker role `budget_eval` publishes `budget_threshold_crossed`, `budget_projection_exceeds_limit` and `budget_not_evaluable` once per budget, period and threshold through the notification service. Setting: `NS_BUDGET_EVAL_INTERVAL_SECONDS`.
- `GET /api/v1/finops/budgets` and `/{budget_id}/status`, scoped by `data.read` on the budget's domain.
- `POST /api/v1/finops/budgets/{budget_id}/cutoff-proposal` drafts a `budget_cap_change` intent for approval by a second person; nothing is applied by this route. The generic draft route stays the approval-gated cap change, so a cut cap can be raised again.
- `budget` policy rule kind (available when the deployment has a Cosmos client), budget status panel and a "Propose cap change" dialog on the pricing page, runbook `docs/runbooks/budgets.md`.
- Copilot and MCP governance tools `list_policies`, `list_violations` and `explain_violation` (`govpolicy.read`), plus the draft-only `request_policy_exception` (a HITL review item) and `draft_enforcement_mode_change` (an action intent to confirm in the UI); present only while the governance policy engine is on (PRP-116).
- One `mcp.tool_call` audit record for every NeuroSphere MCP server tool call: tool, outcome, reason, domain ids and a count, never argument values (PRP-116).
- Run-as identities: `POST /api/v1/catalog/identity/domains/{domain}/run-as` (`catalog.curate`) declares the workload identity an agent, agent version, tool, service or MCP server runs as; the identity id is derived from cloud, customer and client id or resource id (PRP-118).
- `GET /api/v1/catalog/identity/domains/{domain}/subjects/{entity_id}` (`data.read`, audited read `catalog.identity_read`) returns a subject's run-as identities, entitlements and collection state (PRP-118).
- The `entra_identity` connector is built: for declared run-as identities only, it reads the service principal, app role assignments, optional delegated grants and directory roles (Microsoft Graph) and Azure role assignments at configured scopes (ARM), in Commercial and Government (PRP-118).
- The worker identity projection writes one `entitled_to` edge per entitlement with plane and access, ends entitlements a complete run no longer sees, and records the collection state on the identity (PRP-118).
- A "Runs as" field on the registration form and a run-as identity panel on the entity page (PRP-118).
- Route `POST /api/v1/catalog/access/could` (alias `/catalog/access/could`, `data.read`) and a "Who could use this data" panel on the data access page: collected entitlements of run-as identities beside observed use, with coverage that is never complete (PRP-119).
- Advisory recommendation kinds `unused_entitlement` and `excess_write_entitlement`, off by default (`NS_WORKER_DETECT_OVER_PRIVILEGE`, `NS_WORKER_DETECT_UNUSED_ENTITLEMENT_DAYS`) (PRP-119).
- Governance policy rule `identity_entitlement` is now available to build and publish (PRP-119).
- Customer labels: a cloud-neutral label model, a steward-edited label mapping, one precedence rule (steward value, then customer label, then NeuroSphere inference) and routes under `/api/v1/catalog/labels` for status, mappings and unmapped labels (PRP-120).
- A thin, read-only Microsoft Purview connector for existing accounts (classifications and lineage; labels not supported in Government). Purview data governance retires on 2027-11-12 (issue 585) and every screen says so (PRP-120).
- A "Customer labels" admin page, a connected, partial or not connected banner on the data access page, the policy editor and the entity page, and sensitivity and label rows on grounding source entities (PRP-120).
- A read-only Databricks Unity Catalog connector (Commercial only): governed tags, `class.*` classifications and table lineage through fixed Statement Execution queries over system tables, feeding the Customer labels page (PRP-121).
- Lineage export routes under `/api/v1/catalog/lineage-export` that preview and draft a `lineage_push` intent carrying NeuroSphere's agent-to-data lineage, and a "Propose lineage push" panel on the Customer labels page (PRP-121).
- A Unity Catalog lineage push write connector with dry run, read-back verify and rollback of its own objects only. No target is registered yet (`NS_LINEAGE_PUSH_ENABLED` off; Unity lineage REST unverified), so intents stay advisory. Purview lineage push is not built (retiring) (PRP-121).
- A read-only Microsoft 365 Copilot connector (Commercial only): usage and adoption aggregates from the Graph v1.0 Copilot usage report and interaction counts from the Office 365 Management Activity API `Audit.General` feed, emitted as usage reports. Copilot Studio agent inventory is not built (the documented API is delegated-user only) (PRP-122).
- A read-only GitHub Copilot connector (github.com, Commercial only): organization seat counts and daily usage aggregates from the Copilot metrics report API, emitted as usage reports. Audit events are not built. Cursor stays a recorded gap: no official, non-redirected admin API documentation was found (PRP-123).
- A read-only Anthropic Claude connector (api.anthropic.com, Commercial only): daily token, request and USD cost aggregates by model from the Usage and Cost Analytics API, workspaces and API keys as observed draft catalog entries, daily organization-level Claude Code aggregates, and opt-in daily Compliance API Activity Feed counts by type (PRP-125).
- A read-only Entra shadow-AI connector (Microsoft Graph v1.0, Commercial and US Gov L4): per known AI application and UTC day, successful sign-in counts, distinct-user counts and consent-grant counts by admin or user consent, from a dated, cited known-application list plus customer additions and exclusions (PRP-126).
- The `detect.shadow_ai_identity` rule in the detections role (`NS_WORKER_DETECT_SHADOW_AI_*`): one advisory `shadow_ai_finding` per unsanctioned application with its evidence window, first and last day seen, counts, and which sources answered. Approved application ids and catalog aliases sanction an application. The recommendations list and page can filter on the kind (PRP-126).
- AI system register under `/api/v1/risk` and the console page "AI system register" (Governance): group catalog agents, agent versions and model deployments into a system, record a risk tier with questionnaire answers (shown only as "Recorded as <tier> by <person> on <date>"), and write impact assessments that a second person reviews through HITL (PRP-127).
- Permissions `risk.read` (viewer, analyst, steward, admin, security auditor) and `risk.manage` (steward, admin) (PRP-127).
- Optional component `risk_register` with `NS_RISK_REGISTER_ENABLED` and `NS_RISK_REGISTER_BACKEND` (PRP-127).
- Cosmos containers `ai_systems`, `risk_determinations`, `impact_assessments`, `alert_rules`, `incidents`, `attestations` and `attestation_campaigns`, and PostgreSQL migration 0003 (PRP-127).
- EU AI Act control library file `eu_ai_act` (30 rows: 28 articles and Annexes III and IV), read from the EUR-Lex consolidated text of Regulation (EU) 2024/1689 of 27.07.2026, which includes Regulation (EU) 2026/1744 (PRP-128).
- 15 NIST AI RMF subcategory rows in `nist_ai_rmf` for the areas the register, approval, HITL and audit features touch; the 19 category rows are unchanged (PRP-128).
- Tier-to-controls table `compliance/tier_map/tier_obligations.yaml`: controls a customer may review for a system it has recorded at a tier, for the EU AI Act tokens `prohibited` and `high` only (PRP-128).
- Read route `GET /api/v1/risk/domains/{domain}/systems/{system_id}/related-controls` (`risk.read`) (PRP-128).
- Route `POST /api/v1/governance/checks/registration` (`registration.check`): a CI pipeline asks whether an agent version is registered, approved, free of open policy violations, risk-assessed and safety-evaluated, and gets one status and reason code per check plus the PRP-110 result and exit code. It reads and writes one `governance.registration_check` audit record; it approves nothing (PRP-129).
- Permission `registration.check`, held by viewer, analyst, domain steward and admin (GD-45) (PRP-129).
- Optional component `governance_checks` with `NS_GOV_CHECK_ENABLED`, `NS_GOV_CHECK_FAIL_ON`, `NS_GOV_CHECK_MIN_SEVERITY`, `NS_GOV_CHECK_RATE_PER_MINUTE`, `NS_GOV_CHECK_BURST` and `NS_RISK_ASSESSMENT_REQUIRED_TIERS` (PRP-129).
- GitHub composite Action `integrations/github-action/` (stdlib client, GitHub OIDC to Entra federated credential, exit codes 0/1/2, every error is 2) with a sample workflow (PRP-129).
- Docs `docs/integrations/cicd.md` (API, exit codes, operator steps, Azure DevOps and Jenkins `curl` recipes) and `docs/integrations/cicd-verification.md` (PRP-129).
- Owner re-attestation campaigns: a steward starts a campaign with a due date, an optional cadence, reminder offsets and an escalation delay; the accountable person records `still_owned`, `still_needed`, `config_reviewed` or `retire_requested`, and an attested record is sealed and corrected only by a new record (PRP-130).
- Worker role `attestation` (`NS_ATTESTATION_INTERVAL_SECONDS`, `NS_ATTESTATION_SUBJECT_BUDGET`, `NS_ATTESTATION_TIME_BUDGET_SECONDS`): one obligation per subject and cycle, reminders and an overdue notice through the notification outbox, one review per overdue obligation (waive on approval), and the owner stamp for `owner_recertification` (PRP-130).
- Routes under `/api/v1/catalog/attestations` (campaigns, obligations, attest, evidence), the optional API component `attestation` (`NS_ATTESTATION_ENABLED`, `NS_ATTESTATION_BACKEND`) and the permission `attestation.manage` for Domain Steward and Admin (PRP-130).
- The `required_attestation` policy rule kind and console pages `/attestations`, `/attestations/campaigns` and `/attestations/campaigns/detail` (PRP-130).
- Agent and model cards under `/api/v1/cards` and the console page "Agent and model cards" (Governance): one row per field, each with its source (catalog, evaluation result, evaluation record, policy engine, AI system register) or "not recorded", an export hash, and JSON and Markdown export that needs `data.export` and writes one `card.export` audit record (PRP-131).
- Evaluation records under `/api/v1/evaluation/safety`: a steward records the result of a run made with their own tooling (method, time, counts per severity or unknown, pass flag or unknown, evidence pointers, dataset) or derives a record from a stored evaluation result. No text field exists; evidence is pointers only (PRP-131).
- `SafetyEvaluationReader.latest_for(scope, subject_id)` in `neurosphere_core.evaluation.safety` for the CI check and the approval flow to read (PRP-131).
- Optional components `safety_evaluations` and `cards` with `NS_CARDS_ENABLED` and `NS_CARDS_BACKEND` (PRP-131).
- Cosmos containers `safety_evaluation_records` and `product_usage` (declared for PRP-134), and PostgreSQL migration 0004 (PRP-131).
- Alert rules over four signal sources (policy violations, budget threshold crossings, anomaly recommendations, control-evidence worsening) and incidents grouped one per rule and subject, with a bounded timeline, a cooldown before a linked new incident and `signal_cleared` that never resolves (PRP-132).
- Worker role `alerting` (`NS_ALERTING_INTERVAL_SECONDS`, default 60), which publishes `incident_opened` through the notification outbox with a fixed dedup key, so a crash before publishing delivers once (PRP-132).
- Routes `/api/v1/incidents` (list with status, severity, domain, source and entity filters; detail with timeline; acknowledge, assign, comment, resolve, reopen with `If-Match`) and `/api/v1/admin/alert-rules` (customer-level `config.manage`; create, read, update, disable), and the optional API component `incidents` (`NS_INCIDENTS_ENABLED`, `NS_INCIDENTS_BACKEND`) (PRP-132).
- Permission `incident.manage`, held by Domain Steward only; Admin does not hold it (PRP-132).
- Console pages `/incidents`, `/incidents/detail` and `/incidents/rules`, and a link from the map's incident view to a node's open incident (PRP-132).
- GitHub Issues write connector for the `ticket_create` action kind: dry run shows the exact issue, apply creates it, verify reads it back by number, undo closes it with a comment and never deletes it (PRP-133).
- Routes `/api/v1/incidents/{incident_id}/tickets` (panel), `.../draft` and `.../link`: a ticket is rendered from a fixed template over ids and links, checked by the PRP-101 detectors, needs approval by someone other than the requester, and is recorded on the incident as a ticket reference with a timeline entry (PRP-133).
- "Create ticket" panel on the incident detail page for people who hold `incident.manage` (PRP-133).
- Settings `NS_TICKETS_GITHUB_ENABLED`, `NS_TICKETS_GITHUB_REPOSITORY`, `NS_TICKETS_GITHUB_HOST`, `NS_TICKETS_GITHUB_ENTERPRISE_SERVER`, `NS_TICKETS_GITHUB_CREDENTIAL_URI` and `NS_TICKETS_CONSOLE_URL` (PRP-133).
- Verification records for GitHub Issues, ServiceNow and Jira; ServiceNow and Jira are listed as not built with their reasons (PRP-133).
- Chargeback and showback under `/api/v1/finops/chargeback`: the ledger of a domain grouped by cost center with an unallocated row, an allocation coverage figure, estimated and invoiced kept apart, and a chargeback view that counts only invoiced amounts of closed billing periods and lists the rest as pending. CSV and JSON export needs `data.export` and writes one `finops.chargeback_export` audit record before the body is returned. The Chargeback page sits next to Forecast (PRP-134).
- A usage-per-agent table beside the cost centers, from the hourly aggregates. It shows events and known tokens; cost per agent is not available there and is shown as such (PRP-134).
- Product metrics under `/api/v1/metrics/product` and the Product metrics page: recommendation acceptance rate and agent metadata completeness per domain; copilot weekly active users and copilot answer time for customer-level administrators. Each is a measurement with numerator, denominator, window and source; the original PRD figure is printed as a target and nothing is graded. The manual-search comparison is shown as not measurable (PRP-134).
- Copilot usage records in the `product_usage` container: one week-bound digest per person per week and one anonymous document per turn, expiring after 120 days. No principal id, conversation id or question text is stored. Groups under `NS_METRICS_MIN_GROUP` (default 3) are withheld (PRP-134).
- Optional component `product_metrics` with `NS_METRICS_USAGE_ENABLED`, `NS_METRICS_USAGE_TTL_DAYS`, `NS_METRICS_MIN_GROUP`, `NS_METRICS_BACKEND`, `NS_METRICS_DATA_ORIGIN`, `NS_METRICS_DIGEST_SALT` and `NS_CHARGEBACK_MAX_ENTRIES` (PRP-134).
- Optional hybrid search: an embedding port (`Disabled` by default, a deterministic `Fixture` provider for tests, and an endpoint provider for an operator-approved model deployment inside the deployment's own cloud, managed identity only), an in-process cosine index, reciprocal rank fusion, and an Azure AI Search vector leg that stays disabled until a verified matrix row exists. Off by default: with no `NS_EMBEDDING_*` setting and `NS_SEARCH_MODE` unset nothing is constructed and results are unchanged (PRP-135).
- Settings `NS_SEARCH_MODE`, `NS_SEARCH_VECTOR_INDEX`, `NS_EMBEDDING_PROVIDER`, `NS_EMBEDDING_ENDPOINT`, `NS_EMBEDDING_DEPLOYMENT`, `NS_EMBEDDING_MODEL`, `NS_EMBEDDING_REGION`, `NS_EMBEDDING_SKU`, `NS_EMBEDDING_DIMENSIONS`, `NS_EMBEDDING_MAX_ITEMS_PER_REFRESH` (2000), `NS_EMBEDDING_MAX_ITEMS_PER_DAY` (20000) and `NS_EMBEDDING_TIMEOUT_MS`, and the optional component `embedding` (PRP-135).
- Search results can say how they were ranked: `ranking`, `signals_used`, `fallback_reason` on the result and `lexical_score`, `vector_score` on each hit; `SearchRequest.mode` can force lexical (PRP-135).
- Capability matrix rows for `text-embedding-3-small` and `text-embedding-3-large` in Commercial Standard and Government regions, observed 2026-12-21 (PRP-135).
- `search_docs` ranks hybrid when given a `HybridDocsSearcher`, and `tests/evals/semantic_retrieval` compares lexical and hybrid on the docs questions. Offline numbers use the Fixture provider and are a plumbing check, not a quality claim (PRP-135).
- Runbook `semantic-search.md` with the verified Microsoft Learn facts, cost caps and open gates (PRP-135).
- Private-network MCP servers (ADR-0009): a deployment administrator holding `config.manage` at deployment scope can give one registered external MCP server an override, its exact host plus 1 to 8 CIDRs inside 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 or fc00::/7. Every resolved address is still judged at every connection and pinned; metadata, 168.63.129.16, loopback, link-local, CGNAT and NAT64 addresses stay closed even inside a listed CIDR, and the Government boundary still applies (PRP-69).
- `PUT` and `DELETE /api/v1/mcp/admin/servers/{server_id}/private-network` with `If-Match`, audited as `mcp.server.private_network.set` and `.clear` including refusals. New reason codes `private_network_disabled`, `private_network_cidr_refused` and `invalid_private_network_override` (PRP-69).
- `ServerView` gains `private_network`, `private_network_enabled` and `private_network_active`; the MCP server page has a Private network panel with a confirmation showing the exact host and ranges (PRP-69).
- `NS_MCP_CLIENT_PRIVATE_NETWORK_ENABLED` (default `false`). Off, overrides cannot be set and stored ones are ignored. Operator runbook `docs/runbooks/mcp-private-network.md` (PRP-69).
- Compliance library frameworks `gdpr` (20 articles of Regulation (EU) 2016/679) and `nist_800_53_r5` (the 64 controls of the SSP mapping), listed in `/compliance` and served by the existing bundle and export routes (PRP-81).
- `scripts/compliance_library_sync.py` generates the 800-53 library file from `docs/compliance/ssp/control-mapping.yaml`; `--check` and a test fail on drift.
- Admin page `/admin/lifecycle` (area "Holds and requests"): the worker mode in a persistent banner, legal holds placed and released through a confirm dialog, erasure, pseudonymization and deletion requests with dry run on by default and a typed confirmation for a real request, outcomes in plain words, and a read-only residency card (PRP-83).
- `NS_RESIDENCY_APPROVED_REGIONS`: domain creation is refused with `residency_region_not_approved` or `residency_region_wrong_cloud` outside the approved set; `GET /api/v1/admin/platform/residency` reports each domain as inside, outside or unknown, plus the interaction content store (PRP-83).
- Allowed-read audit on catalog entity get and list, lineage, catalog export and recertifications, map viewport, search, neighbourhood and impact, replay trace list and detail, and saved-report list and read, with a test that enumerates every route and fails on a read route that neither audits nor carries a reasoned exemption (PRP-83).
- Optional customer-managed-key parameters on the Cosmos DB, storage and Event Hubs Bicep modules, and an enforcement parameter on the Search module; defaults keep platform-managed keys. Event Hubs needs Premium, and storage, Event Hubs and Search keys are refused in Azure Government (PRP-83).
- Runbook `docs/runbooks/data-protection.md`; GDPR library rows for articles 5, 17 and 44 moved from planned to designed with repository paths (PRP-83).
- `platform` (`azure`, `aws`, `gcp`, `kubernetes`; absent means `azure`) on the capability-matrix row and the deployment manifest, hosting profiles `eks`, `gke` and `kubernetes`, and analytics backend `postgres`. A non-Azure platform is commercial only, never uses `aks`/`appservice` or `fabric`/`synapse`, and never names a Government-looking or `cn-` region. Azure row ids and keys are unchanged (PRP-86).
- Region patterns accept hyphenated AWS and Google Cloud region codes for non-Azure documents; Azure documents keep the ARM form (ADR-0004 amendment, PRP-86).
- `DeploymentProfile.platform`: only rows of the deployment's platform and cloud are read, and an Azure-only service requested on another platform resolves disabled with `platform_not_supported` (PRP-86).
- Credential-reference kinds `aws_secrets_manager`, `gcp_secret_manager`, `kubernetes_secret`, `vault_kv` and `workload_identity`, each with exactly its own members, identifier grammars cited from the provider documentation (2026-12-21) and a refusal of known credential formats. Core refuses them with `credential_kind_not_enabled` until a deployment enables them (PRP-94), and Government never accepts them (PRP-86).
- Capability rows for EKS, RDS for PostgreSQL (Amazon RDS Region list), MSK, S3, Secrets Manager, GKE, Cloud SQL for PostgreSQL, Managed Service for Apache Kafka, Cloud Storage and Secret Manager, with explicit region lists and `authorization_scope: none_claimed` (PRP-86).

### Changed
- Dependency updates, including websockets 17, httpx 0.29, Vite 8.4 and MSAL Browser 5.31 (PR #697).
- The live grant cap reader for proposals is not bound yet; the route answers 409 `grant_cap_read_unavailable` until it is (gate G17).
- MCP `tools/list` for a viewer now includes the three governance reads (PRP-116).
- The generic catalog create, import and update routes refuse `workload_identity` entities with reason `identity_route_required` (PRP-118).
- Data access answers carry `sensitivity_source` per row and `label_coverage`; a PII asset labelled only in the customer catalog is now found (PRP-120).
- Control library version 1.2.0; every golden evidence bundle was regenerated (PRP-128).
- The copilot router reads an optional `app.state.copilot_usage_sink` at turn start and at the terminal event. With none installed behaviour is unchanged (PRP-134).
- `CatalogIndexer` calls optional `begin_refresh` and `finish_refresh` hooks on a sink that has them; no existing sink does, so behaviour is unchanged (PRP-135).
- Compliance library version is `1.1.0`, so bundles carry a new version and digest. The loader refuses control labels over 100 characters.
- SOC 2 and ISO/IEC 27001 Annex A mappings are not shipped: no identifier list could be read without working around a login or an access block. They stay OPEN in the PRP-81 completion note.
- The lifecycle job key now includes the run kind: a real request and a dry run of the same target are separate jobs. Jobs queued before this change keep their old key and do not match new ones (PRP-83).
- Lifecycle request and hold views return `subject_ref` (the first 12 hex characters of the SHA-256 of the subject id) and `target_summary`; the hold view no longer returns `subject_id` (PRP-83).

### Fixed
- The Cosmos notification outbox keeps each row at least as long as the event's dedup window plus one day, so a window longer than 30 days no longer re-announces once the row expires (#571).

### Security
- Apply and remove refuse any fragment or product policy NeuroSphere did not create (`resource_not_owned`); the APIM policy parser refuses DTDs, entities and documents over 256 KiB (PRP-112).
- Tool arguments never reach the decision, the audit record, logs, metrics or the error body; an `enforce` binding whose decision is unavailable denies with `policy_unavailable` (PRP-113).
- A producer may ask only about agents under its own sources; other customers', clouds', sources' and unknown agents get one identical 403 `subject_not_permitted` body. Subjects outside the agent's domain are left out of matching and only counted (PRP-114).
- Decisions have their own per-producer rate limit (`decide_rate_limit_per_minute`, default 600) and never spend the ingest budget (PRP-114).
- Governance tool results are metadata only: no captured content, content reference or principal pseudonym; a schema walk and a canary suite check it (PRP-116).
- An unknown role maps to `admin` with `unmapped_role`, never `read`; grants whose target is not a catalog entity are counted and never create an entity; tokens, headers and vendor response bodies never reach logs, status documents, audit records or stored documents (PRP-118).
- The generic catalog routes cannot write connector labels; a failed, truncated or empty read never removes labels or lowers a value (PRP-120).
- `lineage_push` always needs approval by someone other than the requester and can be drafted only through its own route; Government never registers a push target (PRP-121).
- The connector keeps no per-user, file, thread, agent or text data: undeclared payload fields are dropped at parse time, user ids are pseudonymised before use, and every output passes a content guard (PRP-122).
- The connector keeps no login, name, email, team, editor or content: undeclared payload fields are dropped at parse time, assignee ids are pseudonymised before use, report download links are fetched only from GitHub-owned https hosts without the token, and every output passes a content guard (PRP-123).
- The connector reads no key value or key hint, never groups usage by person, reduces per-actor Claude Code and Activity Feed records to counts in memory (identities only pass the pseudonymizer), never calls a write endpoint or a Compliance API content endpoint, refuses Government configurations before any request, and runs every output through a content guard (PRP-125).
- No person identifier is stored or shown, not even a pseudonym: person fields are never modelled, user and principal ids become per-run hashes used only to count, groups under `min_users_reported` (default 5) show only as "fewer than N", and only GET is sent (PRP-126).
- Cloud-app discovery from Defender for Cloud Apps is not built: its API is Graph beta only (PRP-126).
- `ticket_create` is drafted only by its incident route (the generic, chat and MCP paths are refused) and its maker can never approve it (PRP-133).


## [0.1.0-rc.10] - 2026-12-16

Usability pass (issue 540), third part: no route on the hosted site answers 503 (issue 560).

Contract schemas shipped: the same set as 0.1.0-rc.9. The OpenAPI document changes: the sandbox status and the cost forecast answers gain `available` and `unavailable_reason`, and the forecast `price_version_id` can be null.

Migration ids per target: no new migration on any target.

### Added
- `NS_LIFECYCLE_POLICY_JSON` carries the retention policy as inline JSON text, for a platform that gives a process settings but no files. Set it or `NS_LIFECYCLE_POLICY_FILE`: with both set the policy loads as unset (`ambiguous`). The hosted template sets it when the new parameter `interactionContentRetentionDays` is above 0 (deploy flag `--interaction-content-retention-days`, default 0, needs `governanceProfile` north-star). Until now a hosted site had no way to opt in to keeping prompt and response bodies, so the interaction explorer could not be turned on there (#560).

### Changed
- `GET /api/v1/sandbox/status` answers 200 with `available: false` and reason `sandbox_not_in_deployment` on a deployment that has no sandbox (any `NS_ENV` but `local`). It used to answer 503. A local stack that never ran the sandbox seed gets the same answer with reason `sandbox_not_seeded`. The entity and reset routes answer 404 in both cases. The header drops the "Sandbox mode" switch, a sandbox mode left on in the browser is turned off, and the Sandbox page says the sandbox is not available in this deployment (#560).
- `GET /api/v1/finops/domains/{domain}/forecast` answers 200 with `available: false` when no forecast can be made, with reason `no_cost_history` (no cost recorded in the window) or `price_version_unresolved`. It used to answer 409. `price_version_id` is null in that answer, and an available forecast must still cite its price version (#560).
- The hosted navigation walk fails on any 5xx answer, and `nav-expectations.json` can no longer list one as allowed. The four 503 and 409 allowances it held are gone (#560).

### Fixed
- A stale link or bookmark that names a domain the signed-in user cannot read no longer leaves every panel saying "You do not have access to this data" with no way out: once the API refuses that domain, the header says so and offers a button that switches to a readable domain (#540).
- The admin browser specs no longer fail at random on `aria-hidden-focus`: the accessibility check waits for the app root to be exposed again after a confirm dialog closes, reports the failing element, and the two specs that write to the mock server can pass on a retry (#472).
- The hosted template gives the API the quarantine storage settings and a blob reader role on the quarantine container. Only the workers had the settings, so `/admin/quarantine` answered 503 `quarantine_unconfigured` (#560, #511).
- Briefing layout: the "All pages" button is no longer drawn over the "Domain" label. The top bar folds to a second row when it is full, the header controls stay together, and a long account label is cut with an ellipsis (#560).
- Switching layout no longer leaves the page scrolled with the header out of view. It showed in the Map and Console layouts (#560).
- `seed-access --grant` used a Storage Blob Data Contributor role id that does not exist, so it stopped with `RoleDefinitionDoesNotExist` (#560).
- The hosted deploy's `register` step says why the Cosmos copy of the ownership register was refused and how to refresh it. It used to print only `ForbiddenError` (#560).


## [0.1.0-rc.9] - 2026-12-16

Usability pass (issue 540), second part: the three switchable layouts. The classic single shell is removed.

Contract schemas shipped: the same set as 0.1.0-rc.8, with no schema or OpenAPI change.

Migration ids per target: no new migration on any target.

### Added
- Three switchable layouts, Console, Briefing and Map, each with its own shell and home, chosen per user from the account menu (PRP-142).
- A deployment default layout (`defaultLayout`), overridable by each user (PRP-142).
- Tester note for the three layouts: `docs/accessibility/prp-142-layouts-tester-note.md` (unsigned; an automated pre-check is not a human test) (PRP-142).

### Changed
- Briefing is the built-in default layout. A stored old UI style maps once (ops-console to Console, enterprise-fluent to Briefing) and is not rewritten until the user chooses (PRP-142).
- The browser suites run each layout: the axe and keyboard matrices, the shell, the overview and a new layout switch and page-rules spec; the visual baselines are re-planned as 105 images across the layouts (PRP-142).
- A user who cannot open Admin is told to ask an administrator instead of being linked to Connectors from the Briefing first run and the sandbox page (PRP-142).

### Removed
- The classic single shell, its overview page and its tiles, and the separate UI style choice (PRP-142).

## [0.1.0-rc.8] - 2026-12-15

Usability pass (issue 540), the multi-cloud composition seams and the governance foundations.
This release adds the following:
- deployment owners, navigation gated by derived permissions and no self-approval for any review kind;
- ingestion worker domain access: a visible reason, a grant from the Connectors page and an ingestion state in the system status;
- the deployment target, the API and worker composition seams and the PostgreSQL foundation;
- governance contracts B, the connector runner and estate foundation, and interaction capture sources;
- navigation grouping.

Contract schemas shipped: actions v1, admin v1, audit v1, catalog v1, chart v1, compliance v1, connectors v1, cost v1, deployment v1, errors v1, estate v1, evaluation v1, incidents v1, interactions v1, map v1, notifications v1, policy v1, query v1, recommendations v1, risk v1, scope v1, telemetry v1. New since 0.1.0-rc.7: estate v1, incidents v1 and risk v1; the admin, catalog, connectors, notifications, policy and recommendations areas gained schemas or optional fields (PRP-110, PRP-111, PRP-117). The OpenAPI document adds routes and the `deployment_owner`, `permissions`, `ingestion` and `attention` response fields.

Migration ids per target: the Cosmos target has no migration. PRP-89 adds the PostgreSQL schema migrations in `packages/adapters-postgres`.

### Added
- Deployment owners (issue 540): the Entra role mapping takes an optional `owners` list of user object ids. A listed owner holds viewer, analyst, domain steward, admin and security auditor on every active registered domain (a domain created later is covered after the cache TTL) plus the customer control domain, time-bound to the token. No role, permission or bypass was added, `interaction_investigator` is not part of it, and app-only tokens never match. An owners-only mapping document is accepted.
- `scripts/gates/hosted_demo.py` takes `--entra-owner-object-ids` (validated, never printed). `GET /api/v1/me/access` now also returns `deployment_owner` and the caller's derived `permissions`.
- Connector worker access (#540): `GET`, `POST` and `DELETE /api/v1/admin/sources/connectors/{config_id}/worker-access` report, grant and revoke the ingestion worker's access to a connector's domains. A grant writes a domain membership and a `viewer` role assignment for the worker principal through the identity admin service (audited, no wildcard). It needs customer-level `config.manage` and `policy.manage` on every domain of the connector, and the worker object id (`NS_WORKER_OBJECT_ID`) on the API. A revoke keeps domains another connector still names.
- The Connectors page grants worker access after a connector is created or enabled when the caller holds `policy.manage`, and shows "The ingestion worker has no access to <domain>." with a "Grant worker access" action when it is missing.
- Contracts for the next governance features (PRP-110, PR #532): agent run-as identities and entitlements, customer labels and label mappings, lineage export, assistant usage reports, AI system register with risk tier, impact assessment and attestation, model and agent cards, safety evaluation records, CI registration checks, alert rules, incidents and ticket references. These are shapes only: no page, route, worker or connector uses them yet.
- Two connector write actions (`lineage_push`, `ticket_create`), three recommendation kinds, nine notification event classes and the policy rule kind `identity_entitlement`. A policy with that rule kind can be saved as a draft but not published until the rule is built.
- Three opt-in sources for interaction capture (PRP-111), all off by default and all needing an approved capture policy for the source and domain: the agent SDK, tool call arguments and results on OTLP spans, and the API Management gateway message log. Every source goes through the same capture path at the ingest edge.
- Two producer routes: `POST /api/v1/ingest/capture-scope` tells a producer whether content for one of its sources and a domain would be captured, and `POST /api/v1/ingest/interactions` takes one telemetry event with its content.
- Capture status rows `sdk`, `otlp_tool_parts` and `gateway_log`, with a per-source captured count and `dropped_reasons` counters for content dropped at the edge.
- `neurosphere_agent.capture` in the agent SDK: an explicit capture call, enabled with `NS_AGENT_CAPTURE_ENABLED` and `NS_AGENT_CAPTURE_DOMAIN_ID`, that removes credentials in the agent process before sending and sends nothing without a covering policy.
- A gateway message content query in the Azure Monitor connector and content capture in the gateway poller, switched on with `NS_GATEWAY_POLL_CAPTURE_ENABLED`, paced so telemetry keeps flowing. Not available in Azure Government.
- A live gate script, `scripts/gates/gateway_capture_live.py`, for the gateway source (not run yet).
- A generic `connector_runner` worker role (PRP-117, PR #535) that discovers installed connector packages, runs each stored configuration on its own interval with a per-configuration lease, and records state, coverage and freshness. It is off unless `NS_WORKER_ROLES` includes it.
- Ten estate connector packages (Entra identity, Purview, Unity Catalog, Microsoft 365 Copilot, GitHub Copilot, Cursor, ChatGPT Enterprise, Anthropic Claude, Entra shadow AI, GitHub Issues), all `not_built`: they call no vendor yet.
- An admin Coverage page and `GET /api/v1/admin/sources/coverage`, showing every installed connector. A connector whose worker stops reporting shows as stale, and unknown values are labelled, never shown as 0.
- Connector egress limited to https on each connector's declared hosts, pinned to vetted public addresses; managed-identity tokens only for declared scopes; vendor user ids pseudonymised with a per-configuration salt.
- Two Cosmos containers, `connector_status` and `estate_usage`, and PostgreSQL migration `0002_connector_estate`.
- A verification template and `scripts/connector_estate_check.py`, which fails a connector marked built without a complete verification file, and a generated `docs/connectors/estate-coverage.md`.
- Navigation groups open and close (PRP-140, PR #526). Platform and Admin start closed, the group of the current page is always open, and each browser remembers the other choices (`ns.nav-groups` in local storage, written only when a group is toggled). Group headers are buttons that work from the keyboard and announce their state.
- Operations and sign-off gate evidence from operator-attended runs (PRP-66): live deploy apply and live uninstall PASS in a throwaway resource group; hosted operator checks PARTIAL; the hosted 0.1.0-rc.7 everything-on deploy and signed-in walk PARTIAL (55 of 70 routes); the hosted north-star profile PARTIAL (readiness and seed pass, the governance chain needs a second steward); the map frame rate re-measure recorded as capped by Remote Desktop, not as a hardware result. Sized load, failover, restore, real-Azure ingest, the manual accessibility sign-off and every Government item carry OPEN notes with what closes each.
- ADR-0010 multi-cloud hosting (PRP-85, PR #516). It records the owner decisions of 2026-11-16: a deployment-target axis beside the cloud boundary, one portable backend set, and D-3 to D-12. It also covers the per-port mapping, licence notes, the platform-outputs outline, the threat-model delta, the Azure-only features that degrade, and the OPEN list.
- `NS_PLATFORM` setting (`azure` default, `aws`, `gcp`, `kubernetes`), with `DeploymentTarget`, `PlatformProfile` and `Settings.platform_profile`. Loading fails when `NS_CLOUD=government` is combined with any platform other than `azure`.
- `neurosphere_core.platform.ports`: vendor-neutral `EventPublisher`, `SecretReader`, `TokenProvider` and `TelemetryExporterFactory` Protocols, each with an in-memory reference implementation. The package also re-exports the existing neutral store, search, model, judge, SIEM and analytics Protocols.
- `neurosphere_core.platform.registry` (`PortName`, `BackendRegistry` with the `neurosphere.backends` entry-point group), `neurosphere_core.platform.errors`, the machine-readable port inventory `neurosphere_core.platform.inventory.PORTS`, and the `PlatformOutputs` model and schema. The outputs model holds names only and refuses secret-looking fields.
- Generated port page `docs/dev/platform-ports.md` and the RPO/RTO skeleton `docs/ops/rpo-rto.md`. Every RPO/RTO value is an unmeasured target.
- `tests/architecture`: an AST import-boundary test that fails on a new vendor SDK import outside adapter paths, with a deletion-only `KNOWN_LEAKS` ratchet (52 entries, each naming the PRP that removes it).
- API composition seam (PRP-87, PR #517). Builders obtain every store, client and credential through `ctx.port(...)`, backed by a `Backends` registry that `neurosphere_api.runtime.backends.select_backends` picks for the active `NS_PLATFORM`. On Azure, the Azure provider (`neurosphere_core.platform.azure`, `neurosphere_api.runtime.backends.azure`) builds the same objects as before and never loads the `neurosphere.backends` entry points. Other platforms load entry points only; with no adapter registered, store-backed components report `failed("platform_backend_missing")`, `/readyz` is 503 with reason codes only, and no Azure environment probe is built.
- Five adapter workspace packages: `neurosphere-adapters-postgres` (`asyncpg`), `-kafka` (`aiokafka`), `-objectstore` (`boto3`, `google-cloud-storage`), `-cloudauth` and `-models` (`boto3`, `google-auth`). The AWS SDK is `boto3` with `asyncio.to_thread`, not `aiobotocore`, which can't share a lock with `boto3` 1.44. Each is a registration stub with its dependencies pinned in `uv.lock`, `docs/licenses.md` and ADR-0002. `neurosphere-core` gains `opentelemetry-exporter-otlp-proto-http`. The new `portable` pytest marker is deselected by default.
- Composition snapshot goldens (`services/api/tests/composition_snapshot`) and a Cosmos container-binding golden (`services/api/tests/runtime_backends/goldens`), captured before the refactor, prove there is no Azure change. A new AST test fails when a builder imports `azure`, names a `Cosmos*` class or calls `ctx.cosmos_client()` directly.
- `neurosphere_core.clients.errors.register_translator` and `is_not_found`: the SDK error translator is now a registry, with the unchanged Azure mapping in `neurosphere_core.platform.azure.errors`. Callers that never import a provider still get the Azure translator, loaded on first use.
- `neurosphere_api.health.probes.probes_for_platform`: on Azure it returns the same probes as `probes_from_env`.
- Worker composition seam (PRP-88, PR #520). All 15 worker roles get their stores, event consumer and object stores from `neurosphere_workers.runtime.backends.select_worker_backends`, which picks the provider for the active `NS_PLATFORM`. On Azure, `runtime/backends_azure.py` builds the same objects as before and never loads the `neurosphere.backends` entry points. Azure is the only platform with registered backends so far.
- `neurosphere_core.eventstream`: the `EventConsumer` port, an in-memory implementation and an Event Hubs adapter. The position is committed only after the handler returns, and the optional `on_committed` callback runs after the commit.
- `neurosphere_core.objectstore`: the `ObjectStore` port, an in-memory implementation and an Azure Blob adapter. `put_if_absent` returns whether the object was created.
- Shared conformance checks for both ports in `tests/conformance/eventstream` and `tests/conformance/objectstore`, for later Kafka, S3 and Google Cloud Storage adapters to run against.
- Composition and container-binding goldens for the worker roles (`services/workers/tests/worker_backends`), and an AST test that fails when a neutral worker module imports Azure.
- PostgreSQL stores for AWS, GCP and Kubernetes (PRP-89, PR #525): catalog and its relationships, catalog review queue, access policy and policy administration, revocations, audit chain and admin configuration. They are used when `NS_PLATFORM` is not `azure`. Azure deployments are unchanged. `/readyz` stays at 503 on these platforms until PRP-90 and PRP-91 add the remaining stores.
- Schema command `python -m neurosphere_adapters_postgres.schema` with `--check`, `--apply` and `--generate`. The API never changes the schema; it checks it at startup and reports the readiness step `postgres`.
- `NS_POSTGRES_*` settings. Outside `NS_ENV=local`, passwords are refused and connections must be encrypted. Token sign-in arrives with PRP-94.
- Shared conformance checks for policy, revocation, audit, admin configuration, the catalog and the review queue. They run on the in-memory stores, on PostgreSQL 18.7 and, for the first four, on the Cosmos emulator. `scripts/portable/run_conformance.py` and the `portable-conformance` workflow run them.
- Runbook `docs/runbooks/postgres.md`.

### Changed
- Self-approval is forbidden for every review kind, including relationship, evaluation dispute, recommendation and policy exception reviews. A stored review policy can no longer switch it off: an existing stored `false` is read as `true`, and writing `false` is refused (`self_approval_pinned`). An owner who holds several roles still needs a second person.
- Navigation entries are gated by the permission their API needs, taken from what the server derived for the caller instead of the ID token role claims, so a signed-in user is not shown pages whose API answers 403 (audit, compliance, governance trail, interactions, review queue, workspaces and every admin area). The `owner` token value is no longer displayed as Steward.
- A Foundry discovery run that fails because the worker cannot reach its domain is recorded with the reason `worker_domain_access_missing` instead of `tick_error`.
- The First sources table shows a loading state while the source status loads; "status unavailable" now means the request failed.
- The `gateway_poll`, `billing_export` and `azure_monitor_ai` roles check, at the start of every tick, that the ingestion worker has access to each domain of their connector. When it does not, no events are posted and the run is recorded as failed with the reason `worker_domain_access_missing` (before, events were silently dropped by the catalog projection while the run reported success). The catalog projection logs a count-only warning (no ids) at the 1st, 2nd, 4th, 8th... out-of-scope drop.
- `GET /api/v1/admin/system/status` carries `ingestion` (`ok`, `no_data` or `failing`, with a reason code) and `attention`, derived from the stored connector run statuses; the first-run checklist gains the item `ingestion.sources`. `/readyz` is unchanged.
- The catalog entity type filter accepts all 15 entity types, and a notification subscription can select all 25 event classes.
- Credential detectors replace a labelled credential value whole, whatever its length.
- A `payload_ref` supplied by a producer in telemetry is dropped on `/events` (and on the new content route) and counted; only the capture pipeline sets it.
- The OTLP edge reads the resource attribute `neurosphere.domain_id` and stamps the domain when it belongs to the producer's own cloud and customer, so OTLP spans can be captured.
- `NS_GATEWAY_POLL_CAPTURE_ENABLED` is honoured for gateway pollers configured on the admin connector page too.
- The agent SDK drops tool call arguments and results from exported spans and counts them.
- The side navigation has nine groups instead of six: Review & curation, Platform and Admin are split out of Governance, and "Find an agent" moves from Quality to Agents. No label, route or permission changed.
- Gate register rows G01, G02, G07, G09, G12 and G17 cite the new evidence and add no production, SLA, Government or authorization claim.
- `docs/PRD.md`, `PRP.md`, `docs/ARCHITECTURE.md`, `CLAUDE.md` and `AGENTS.md` now put hosting on Azure, AWS, GCP and on-prem Kubernetes in scope by owner decision. On-prem includes an air-gapped, non-classified install. The original PRD sections 5a-5g are restored alongside v1.2, and Government stays Azure-only. Azure behaviour is unchanged.
- The Cosmos classes moved to `*_cosmos` modules (`policy_admin_cosmos`, `gateway.records_cosmos`, `lifecycle.jobs_cosmos`, `sandbox.repository_cosmos`) with shared helpers in `*_common` leaf modules, and the Event Hubs publisher moved to `ingest.publisher_eventhubs`. The old import paths keep working through PEP 562 shims. `ingest.publisher.Publisher` is now an alias of `EventPublisher`.
- The model adapters (`ApprovedEndpointAdapter`, the REST helper, gating) and `EndpointJudge` accept a `TokenProvider` as well as an Azure credential. The copilot builder passes an `AzureTokenProvider`, and bearer headers are byte-identical.
- The architecture ratchet `KNOWN_LEAKS` drops from 52 to 31 entries, now that the API builders, `compose.py`, the split modules, `clients/errors.py`, both `lifecycle_delete.py` modules, the model adapters and `gateway/dependencies.py` are clean.
- On a platform with no registered backend, the worker process logs `capability_unavailable` with reason `platform_backend_missing` and exits with code 3. It never falls back to Azure.
- The archive and quarantine sinks, the archive reader, the lifecycle archive backend and the API replay reader take an `ObjectStore`. They still accept an Azure container client.
- The archive and quarantine sinks now report timeouts, connection errors and every 5xx response as transient dependency errors. Some of these used to surface as raw SDK errors.
- The Cosmos outbox, checkpoint and apply-record stores moved to their own modules. The old import paths keep working.
- The architecture ratchet `KNOWN_LEAKS` drops from 31 to 18 entries.
- The platform port inventory lists the PostgreSQL stores for AWS, GCP and Kubernetes.
- An adapter package can register a startup step through `neurosphere_core.platform.startup`, and the API waits for it before it reports ready.

### Fixed
- Worker access (#540 review follow-ups): a revoke refuses (409 `connector_list_truncated`) instead of acting on a possibly truncated connector list; a grant answers 403 `worker_assignment_spans_unmanaged_domains` before any write when the worker's shared assignment names domains the caller cannot manage.
- `scripts/gates/deploy_apply_live.py` writes a scope timestamp the register accepts (`Z`, not `+00:00`).
- The hosted navigation walk keeps every route result when a route fails (Playwright restarts the worker after a failure), so `nav-walk.json` no longer lists every route as unfinished.
- The hosted north-star seed creates catalog entities after a 403 lookup (the catalog answers 403, never 404, for a missing id), and teardown records such a lookup as absent.

### Security
- Labelled credentials longer than 512 characters were only partly redacted; the rest of the value could be stored. They are now replaced in full.
- Connectors cannot write governance decisions: approval, classification, ownership, grants and steward-curated relationships stay out of reach of every connector.
- The audit table refuses UPDATE, DELETE and TRUNCATE in the database. Audit verification also reports records that were moved or planted outside the chain.

## [0.1.0-rc.7] - 2026-12-08

North-star governance acceptance, agent onboarding, copilot docs retrieval and ingest scaling.
This release adds the following:
- the north-star governance scenario, the governance trail and the hosted `north-star` profile;
- the agent SDK, gzip ingest and the quarantine view;
- the copilot `search_docs` tool and the groundedness set;
- ingest back-pressure and autoscaling;
- live gate evidence from the PRP-64 Azure runs;
- a fix so the API image serves `/realtime/ws`.

Contract schemas shipped: actions v1, admin v1, audit v1, catalog v1, chart v1, compliance v1, connectors v1, cost v1, deployment v1, errors v1, evaluation v1, interactions v1, map v1, notifications v1, policy v1, query v1, recommendations v1, scope v1, telemetry v1. No contract schema changed since 0.1.0-rc.6. The OpenAPI document only adds routes: the governance trail and the admin quarantine reads.

Migration ids per target: no migration was added since 0.1.0-rc.6.

### Added
- North-star governance acceptance test `tests/integration/real_stack/test_north_star.py`: register and approve an agent version, capture and classify its interactions, open a policy violation, notify the steward, suspend the version through maker-checker, and verify the governance trail, the audited content read and a secrecy sweep against the local emulators (PRP-109, PR #467).
- `GET /api/v1/governance/trail` and the governance trail page (`/governance/trail?violation_id=`), linked from the violation page; ten steps with audit ids, `complete` and `chain_verified` (PRP-109, PR #467).
- Governance demo world, local notification sink (compose profile `governance`) and `make north-star-up`, `north-star-check`, `north-star-down` (PRP-109, PR #467).
- Hosted `governanceProfile` (`off` or `north-star`) for the demo and App Service templates, the `deploy-hosted.yml` `governance_profile` input and `north-star-readiness` job, `scripts/gates/north_star_seed.py`, `north_star_teardown.py`, the hosted spec `frontend/tests/hosted/north-star.spec.ts` and the offline evidence validator `scripts/gates/north_star_evidence.py`. The hosted run stays OPEN until an operator runs it (PRP-109, PR #467).
- North-star demo walkthrough `docs/walkthroughs/north-star.md` (PRP-109, PR #467).
- Live gate evidence from operator-approved Azure runs (PRP-64): G17 APIM observe (two runs; phases 1-4 passed live, no gateway log row observed), G16 judge (one synthetic live call), G04 Azure Monitor connector read (access and contract, zero records), G12 live ingestion (Event Hubs and Cosmos each pass a read-only check), G03 in-region graph benchmark, copilot first live turns, copilot live groundedness (two runs, throttled and not a valid measurement) and first-token timing (target not met). Items that did not run (G17 manage, SIEM sink, analytics adapters, Foundry and billing connectors, Bedrock) carry OPEN notes with what closes each.
- Agent SDK `neurosphere-agent` (`connectors/agent-sdk-python`): `init`, `agent_span`, `emit_event`, `verify_connection`, `flush` and `shutdown`; sends OTLP/JSON with the producer bearer token from `NS_AGENT_INGEST_TOKEN`, drops prompt and response attributes before send, and sets the tool, service and MCP identity attributes the edge maps (PRP-79, PR #473).
- The ingest edge accepts `Content-Encoding: gzip` on every ingest route, with bounded streaming decompression capped at `max_body_bytes` (PRP-79, PR #473).
- Quarantine read API `GET /api/v1/admin/quarantine` and `GET /api/v1/admin/quarantine/{doc_id}` for customer-level administrators, bounded by `NS_QUARANTINE_LIST_MAX_BLOBS` and reporting `truncated`; optional readiness component `quarantine_reader` (PRP-79, PR #473).
- Quarantine admin page `/admin/quarantine`: list, filter, reason meanings, record detail and the replay command for operators; replay stays a CLI action (PRP-79, PR #473).
- Quickstart `docs/connectors/quickstart.md` ("connect your agent in ten minutes") and runbook `docs/runbooks/quarantine.md`; the local-stack tests run the quickstart code from the doc (PRP-79, PR #473).
- Copilot tool `search_docs` with three sources (PRP-80, PRs #479 and #481), each record cited with its own kind (`document`, `telemetry_summary`, or the catalog entity type):
  - `product_docs`: lexical BM25 over a built docs site.
  - `catalog`: the caller-scoped catalog graph search.
  - `telemetry_summaries`: per-agent and per-domain summaries from hour and day aggregates, with unknown values written as "unknown" and a 300 s cache.
- How `search_docs` is reached and limited: it is registered for the copilot only, never for MCP or reports. Model text reaches the catalog only as normalized tokens. Sources that cannot run are listed in `sections_omitted` (PRP-80, PR #481).
- Settings `NS_COPILOT_DOCS_DIR` and `NS_COPILOT_DOCS_BASE_URL`. The docs corpus loads once at startup and is capped at 5000 chunks and 20 MB. An unset or unreadable directory is logged as a reason code and never fails startup or `/readyz` (PRP-80, PR #481).
- Copilot citations carry an optional `url` for documents and `window_start`/`window_end` for telemetry summaries. The dock renders document citations as safe external links and shows a summary's window (PRP-80, PR #481).
- Groundedness set `tests/evals/copilot_groundedness` (PRP-80, PR #481):
  - 100 operator questions in seven categories, with recorded transcripts replayed through the real engine and tools.
  - A programmatic judge and a negative control. The offline run passes 100/100.
  - An operator-only live runner (`pytest -m live`, needs `NS_LIVE_APPROVED=1`) that writes dated evidence under `docs/evidence/copilot-groundedness/`.
  - The live run is still OPEN.
- Helm `copilot:` values block. It renders `NS_COPILOT_*` on the api container only, defaults to `disabled` and holds names only (PRP-80, PR #481).
- Ingest backpressure: `NS_INGEST_MAX_IN_FLIGHT` caps concurrent ingest requests per API process, and an over-limit request gets HTTP 429 with the new reason `ingest_overloaded` (PRP-84).
- `NS_INGEST_PUBLISH_CONCURRENCY` bounds concurrent Event Hubs publishes per process (PRP-84).
- A `WEB_CONCURRENCY` override sets the API worker process count, and a multi-instance test checks that the limits hold per process (PRP-84).
- Helm `autoscaling.*` values add an HPA or a KEDA ScaledObject, a PodDisruptionBudget, and `workers.pools`. Only ingestion scales (#494); the other worker roles stay pinned (PRP-84).
- App Service autoscale for the API, off by default, with workers pinned (PRP-84).
- Ingest end-to-end probe and runner under `tests/load/ingest_e2e`, which write dated evidence (PRP-84).
- Runbook `docs/runbooks/ingest-scaling.md` covers limits, scaling signals and tuning (PRP-84).

### Changed
- Gate register rows G01, G03, G04, G07, G12, G16 and G17 cite the new evidence and keep every claim as narrow as the evidence (no production, SLA, Government or authorization claim).
- Real-Azure throughput and autoscale profiles remain OPEN (PRP-66); this change was verified against the local emulator stack only (PRP-84).

### Fixed
- **infra:** the hosted `everything-on` profile no longer sets `NS_MCP_AUDIENCES`. Its JSON-list
  value started with `[`, which ARM re-reads as a template expression inside the nested App Service
  module, so the deployment failed with `InvalidTemplate`. The MCP server already defaults its
  audience to `NS_MCP_RESOURCE_SERVER_URL`, so the accepted audience is unchanged. A new offline test
  fails when any rendered app setting is a JSON array literal.
- **api:** `websockets` is now an explicit runtime dependency of `services/api`. Plain `uvicorn`
  has no WebSocket library, so the API images logged "No supported WebSocket library detected"
  and returned 404 for `/api/v1/realtime/ws`. A new test fails if uvicorn cannot resolve a
  WebSocket protocol class.
- The system-settings route now stores the `interaction_capture` and `notifications` settings, so capture and notification channels can be turned on without writing the store directly (PRP-109, #466).
- Cosmos admin config rows keep explicit nulls, so a stored `interaction_capture` setting (and `mcp_server` with a null credential) reads back (PRP-109, #468).
- Captured interactions carry the event's agent id, so content policies can open violations on real captures (PRP-109, #468).
- A verified `agent_version_suspend` resolves the violations named in its evidence with the intent id and an audited `govpolicy.violation_resolve`; a later evaluator run does not reopen them from the same evidence (PRP-109, #468).
- Concurrent audit appends to one chain no longer drop captures: appends are serialized per chain within a process and back off on cross-process collisions (PRP-109, #468).

### Security
- Bumped `filelock` to 4.3.3 in `uv.lock` to clear the pip-audit findings on 4.2.4.


## [0.1.0-rc.6] - 2026-12-01

Governance core and the hosted real-tenant path. This release adds the following:
- interaction capture with typed redaction, an encrypted store, retention and legal hold;
- the interaction explorer;
- the governance policy engine and its pages;
- notification channels;
- the agent approval gate;
- catalog registration completeness;
- live map filters;
- hosted environment hardening;
- the real-tenant hosted mode;
- the hosted `everything-on` profile.

Contract schemas shipped: actions v1, admin v1, audit v1, catalog v1, chart v1, compliance v1, connectors v1, cost v1, deployment v1, errors v1, evaluation v1, interactions v1, map v1, notifications v1, policy v1, query v1, recommendations v1, scope v1, telemetry v1. Changes since 0.1.0-rc.5 are additive (new schema files and optional fields); no area moves to v2.

Migration ids per target: no migration was added since 0.1.0-rc.5.

### Added
- Tool, service and MCP server identity on OTLP spans (PRP-100). The OTLP edge reads
  `gen_ai.tool.name` on tool spans, the called service (`server.service.name`, then the
  deprecated `service.peer.name` and `peer.service`, then the resource `service.name`) and, on MCP
  client spans, `server.address`, into the telemetry `tool`, `service` and `mcp_server_ref` fields.
  Values are length-capped and validated; an invalid value is dropped and counted in the 202
  body's `dropped_fields` (attribute and reason only, never the value), and the span is still
  accepted. Events that carry this identity are stamped `schema_version` 1.1.0. Attribute names,
  sources and stability are recorded in `docs/connectors/verification/otel-genai-tool-service.md`.
- Per-tool and per-service aggregate series. The aggregates worker rolls up calls, errors,
  unknown outcomes and p50/p95 latency for each tool (`tool_call` spans) and each service (any
  span that names one) under the subject kinds `tool` and `service`, readable through the
  existing `SubjectMetricsReader` with the same health thresholds as agents. Canonical tool and
  service ids are derived from the event scope and the external id; an id outside the canonical
  alphabet gets no series.
- `neurosphere_core.classification` (PRP-101, PR #407): a pure, dependency-free library that
  finds structured sensitive identifiers and credentials in text and replaces them with typed
  PRP-99 placeholders (`[[ns-redacted:<category>]]`), carrying no hash, length or partial value.
  Detectors: private keys, JWTs, bearer tokens, cloud access keys, verified vendor key formats,
  Azure Storage / Event Hubs / Service Bus connection strings and SAS signatures, URLs with
  userinfo, credential assignments (including chained labels, `:=`/`=>` style operators, CLI flags
  and JSON-escaped text), long opaque runs, payment cards (Luhn), IBAN (mod 97), US SSN
  (structure rules), email, phone, IPv4/IPv6, MAC and GUID, plus customer dictionaries and
  bounded customer regex patterns (static safety check, refused shapes reported as
  `pattern_unsafe`). Credentials are always replaced; other categories follow a per-category
  redact/keep configuration (default redact).
- `redact(...)` engine: NFKC and default-ignorable-character normalization, credential-first
  overlap resolution, findings with placeholder offsets and the PRP-70 `sensitivity_category`,
  a time and size budget, a post-redaction self-check, and a fail-closed `RedactionFailed`
  result (`detector_error`, `budget_exhausted`, `pattern_unsafe`, `input_too_large`) that never
  returns input text. Versioned detector set (`ns-detectors-1.0.0`) with a configuration digest.
- A seeded synthetic corpus with per-detector precision and recall; CI gates the eight credential
  categories and Luhn-valid payment cards at recall 1.0. Runbook:
  `docs/runbooks/content-classification.md` (coverage: structured identifiers only). No caller
  yet: PRP-103 wires it into opt-in interaction capture.
- Encrypted interaction content store (PRP-102): AES-256-GCM envelope encryption with a fresh
  data key per interaction, wrapped by an Azure Key Vault key over REST (`RSA-OAEP-256`, vault
  host checked against the deployment cloud) or, under `NS_ENV=local` only, a local file key.
  Nothing calls the store yet: content capture arrives with PRP-103 and stays off by default.
- The store accepts only redacted, secret-free content validated against the `RedactedContent`
  JSON Schema, and refuses every write unless the customer retention policy sets
  `retain_prompt_response_bodies` and has an `interaction_content` rule.
- Lifecycle data class `interaction_content`: legal holds keep content, expiry purges the blob
  and the index document together, an interrupted purge completes on the next run, export is
  metadata only and pseudonymize deletes the content.
- Cosmos containers `interaction_index`, `interaction_capture_policies`, `policy_definitions`,
  `policy_violations`, `policy_exceptions` and `notification_outbox`.
- Runbook `docs/runbooks/interaction-audit.md` with the verified Key Vault and `cryptography`
  facts.
- Opt-in interaction capture at the ingest edge (PRP-103). Off by default at four levels: the
  `interaction_capture` stored setting, the retention opt-in, an approved active capture policy,
  and a match on the producer's registered source and the event's domain. When all hold, the
  body fields the guard drops are detected and redacted (credentials always, payment cards
  unless kept), encrypted and stored; the event carries only a metadata `payload_ref`. Failures
  store nothing and mark the event `redaction_failed`; capture is shed before telemetry under
  load.
- Capture policy store and matcher with distinct off reasons, and the
  `apply_capture_policy_change` and `read_back_capture_policy` functions for PRP-108's executor.
  No API route creates or changes a policy.
- Read-only admin routes `GET /api/v1/admin/interactions/capture-policies`,
  `GET /api/v1/admin/interactions/capture-policies/{policy_id}` and
  `GET /api/v1/admin/interactions/capture-status` (`config.manage`), the `Admin > Capture`
  page and the optional readiness component `interaction_capture`.
- The worker registers the `interaction_content` lifecycle target when the interaction index
  and content container are configured.
- A negative test per metadata-only guard with capture on.
- Settings `NS_INTERACTION_CAPTURE_QUEUE_CAPACITY` (default 64) and
  `NS_INTERACTION_CAPTURE_MAX_ITEMS_PER_REQUEST` (default 100) on the API, and
  `NS_INTERACTION_CONTENT_CONTAINER` and `NS_INTERACTION_CONTENT_STORAGE_ACCOUNT` on the worker
  (must match the `interaction_capture` stored setting).
- Interaction explorer (PRP-104, closes #388): the only path by which a person sees captured
  interaction content. New permissions `interaction.read` and `interaction.export`, held only by
  the privileged, time-bound role `interaction_investigator` (admin holds neither, GD-2); an
  assignment longer than 7 days is refused with `role_assignment_too_long`.
- Metadata explorer routes `GET /api/v1/domains/{domain_id}/interactions` and
  `.../interactions/{interaction_id}` (`data.read`; filters by agent, principal, time, tool,
  data asset and detected category; bounded pages; allowed-read records
  `interaction.search` and `interaction.metadata_read`). No content field.
- Audited content read `POST .../interactions/{interaction_id}/content-reads`: a PRP-99 purpose
  code (optional case record id) is required, and one fail-closed `interaction.read` audit
  record, with the purpose bound into `state_digest`, is appended before anything is decrypted.
  The stored redacted content is returned with `Cache-Control: no-store`.
- Bounded export `POST .../interaction-exports` with manifest and bundle routes: at most 500
  interactions from one domain (`excluded_count` for the rest), at most 5 open exports per
  investigator (429 `interaction_export_limit_reached` with `Retry-After`), 24-hour expiry,
  creator-only access, the bundle sealed with the content envelope under `exports/` in the
  content container, and fail-closed `interaction.export` and `interaction.export_download`
  records.
- Replay payloads for investigators: `include_payload=true` with `purpose_code` (and optional
  `case_ref`) attaches span bodies through one audited batch read per trace; more than 100
  interactions is 422 `interaction_batch_too_large`. Everyone else keeps the payload-free
  detail.
- Optional readiness component `interaction_explorer` (503 `interaction_explorer_unconfigured`
  while off, with the off reason logged).
- PRP-105's `content_rule` policy kind is now available where interaction storage is
  configured: an index-only finding reader (category counts and interaction ids, never content)
  is bound in the API and the policy evaluation worker.
- The page `/interactions` (Governance, Interactions): list and filters, findings with the
  "structured identifiers only" coverage label, a purpose dialog before revealing content, and
  the export flow with its manifest.
- Runbook section "Interaction explorer, audited content reads and export" in
  `docs/runbooks/interaction-audit.md`.
- Governance policy engine core (PRP-105), detective only. Policies are versioned documents of
  typed rules from a closed list (no expression language); drafts with an unknown kind or bad
  parameters are refused with `invalid_schema`, and a published version is immutable.
- Seven rule evaluators (`model_allow_list`, `data_sensitivity_access`, `residency`,
  `required_owner`, `required_approval`, `registration_required`, `content_rule`) and a plugin
  extension point (`neurosphere_core.governance.policy.rule_plugins`) for later kinds. A kind
  without an evaluator is reported `evaluator_unavailable` and refused at publish with
  `rule_kind_unavailable`.
- Worker role `policy_eval`: de-duplicated violations with evidence ids and no content, resolved
  only after a complete, untruncated run of the rule. Settings
  `NS_POLICY_EVAL_INTERVAL_SECONDS` (300), `NS_POLICY_EVAL_SUBJECT_BUDGET` (5000) and
  `NS_POLICY_EVAL_TIME_BUDGET_SECONDS` (120).
- Time-boxed policy exceptions through the HITL `policy_exception` review kind; the requester
  can never approve their own request.
- Enforcement bindings (`admin_kind: enforcement_binding`), created at `audit` (or `off`);
  `enforce` is only reachable through an approved `enforcement_mode_change` action.
- `PolicyDecider.decide` for later enforcement points: `deny` only under an `enforce` binding
  with no active exception, never from a failure.
- Routes under `/api/v1/governance/policy` (policies, versions, draft, publish, retire,
  violations, exception requests, exceptions, bindings, status), the permissions
  `govpolicy.read` and `govpolicy.manage`, the optional readiness component
  `governance_policy` and settings `NS_GOVPOLICY_ENABLED`, `NS_GOVPOLICY_BACKEND`,
  `NS_GOVPOLICY_EXCEPTION_MAX_DAYS` and `NS_GOVPOLICY_LOCAL_SEED_FILE` (local only).
- Each published policy is projected to the catalog `Policy` entity.
- Runbook `docs/runbooks/governance-policy.md`.
- Governance policy pages (PRP-106) under the Governance navigation group: Policies
  (`/governance/policies`), the policy page (rules, versions, a version diff and bindings with
  each point's capability statement; `sdk` always reads "cooperative, not a control"), a typed
  draft editor with one bounded form per rule kind and no free-text rule field, Violations and the
  violation page (evidence links to the catalog, the interaction explorer metadata view and audit;
  no interaction content is fetched), and Policy exceptions.
- Publish and retire from the policy page draft executor intents through the PRP-105 routes and
  show the returned intent; the policy keeps the status the server reports (advisory until
  PRP-108).
- Exception requests from an open violation open a `policy_exception` review item; decisions stay
  in the review queue (`catalog.curate`, no self-review).
- Draft saves use `If-Match`; a concurrent save shows "changed by someone else, reload" on 409
  `stale_version` and never overwrites.
- Mock API module `governance-policy` with stable fixture ids for later specs, axe samples and
  real-stack route entries for the six routes.
- Notification channels and subscriptions (PRP-107): a notification now leaves the system.
  Channels (`admin_kind: notification_channel`) are group-addressed and hold only Key Vault
  secret references for the endpoint and the signing key; subscriptions
  (`admin_kind: notification_subscription`) pick a channel, a domain, event classes, audience
  roles and a minimum severity.
- Durable outbox (`notification_outbox`) with de-duplication, bounded exponential retry (the
  `notifications` system setting: `max_attempts` 8, `retry_base_seconds` 30, capped at 15
  minutes) and states `pending`, `sending`, `delivered`, `failed`, `dead_lettered`,
  `suppressed`. Rows hold ids, a short title and a link, never a body or content.
- Recipient scope: a subscription is delivered only when its domain covers the event and its
  owner holds `data.read` there, checked at publish and again at delivery (`suppressed` with
  reason `scope` otherwise).
- Egress guard for every send: allowed host by DNS label, private and metadata address refusal,
  connection pinned to the vetted address, no redirects, body, response and time caps, the
  Government cloud boundary, and a local-sink exception for `NS_ENV=local` only.
- Generic webhook sender with `X-NeuroSphere-Signature` (HMAC-SHA256 over timestamp and body)
  and a Teams Workflows webhook sender (Adaptive Card; Commercial and GCC tenants only). Email is
  `not_built`: every verified transport needs a paid, operator-provisioned Azure Communication
  Services resource.
- Worker role `notifications` (opt-in through `NS_WORKER_ROLES`) with counters
  `ns.notifications.delivered`, `.suppressed`, `.failed`, `.tick_skipped`, `.audit_failed`.
- HITL assignment, escalation and expiry events and policy violation and exception events are
  published to the outbox; the audit-only notifier stubs are unchanged.
- Admin routes under `/api/v1/admin/notifications` (customer-level `config.manage`) and the page
  `/admin/notifications` with delivery status counts and a test-send button; the optional
  readiness component `notifications`.
- Runbook `docs/runbooks/notifications.md` and verification notes
  `docs/connectors/verification/notifications-teams.md` and `notifications-email.md`.
- Five approved platform-control action kinds for NeuroSphere state, with audited apply/read-back verification and bounded rollback snapshots; AgentVersion submit/status/suspend routes and approval panel (PRP-108, PR #433).
- Platform-control operator runbook covering canonical targets, second-steward approval, REST-only capture/binding drafting, process disable and hosted container prerequisites; refreshed API reference.
- Telemetry agent identity resolution (PRP-137): OTLP spans that carry only an external agent id
  now count for the catalog agent that sent them. The workers resolve the id at read time through
  `external_id` alias documents, so the archive is not rewritten. An id with no alias gets a
  deterministic derived id and a draft agent marked `discovered_from = "telemetry"`; the event is
  never dropped.
- `PUT` and `GET /api/v1/agent-identity/domains/{domain}/aliases` to declare, repoint and look up
  an alias (`catalog.curate` to write, `data.read` to read, audited, with a `reresolve_needed`
  hint and the exact job arguments).
- Operator job `python -m neurosphere_workers.agent_identity reresolve` that re-applies an alias to
  archived events in the aggregates window, idempotently, and prints a JSON report.
- Domain attribution for OTLP events at read time, with the operator setting
  `NS_AGENT_IDENTITY_DISCOVERY_DOMAIN`; settings `NS_AGENT_IDENTITY_POSITIVE_TTL_SECONDS`,
  `NS_AGENT_IDENTITY_NEGATIVE_TTL_SECONDS` and `NS_AGENT_IDENTITY_RESCAN_MAX_EVENTS`.
- The Foundry discovery poller writes an alias for each discovered agent that has an external id.
- Runbook `docs/runbooks/agent-identity-resolution.md`.
- Hosted "real tenant" data mode (PRP-139): `infra/demo/main.bicep` and `infra/appservice/main.bicep`
  take `dataMode` (`demo` default, `real-tenant`) and `customerId`. Real-tenant mode sets the
  customer id on both sites, turns the `foundry_discovery`, `gateway_poll` and `billing_export`
  worker roles on and sets `NS_HOSTED_DATA_MODE`. Commercial only; Government is refused.
- Per-resource read access for the gateway path in `connector-rbac.bicep`: Log Analytics Data
  Reader for the workers identity on one workspace and API Management Service Reader for the API
  identity on one service, through the new `logAnalyticsWorkspaceIds` and `apimServiceIds`
  parameters. No assignment at resource-group or subscription scope.
- `scripts/gates/hosted_real_tenant.py` with `access-plan` (read-only plan of role assignments),
  `access-apply` (applies only assignments approved one by one), `bootstrap-worker` and `verify`
  (PASS, FAIL or OPEN per source; a source that is not connected is OPEN, never PASS).
- `scripts/gates/hosted_purge_synthetic.py` with `plan` and `apply`: a dry-run-first, confirmed
  removal of the synthetic estate, scoped to the retired synthetic customer, with counts-only
  evidence.
- Connector run status: each connector role stores the state, reason code, last success time and
  counts of its last run. `GET /api/v1/sources/status` gives any domain reader the state of the
  four first sources; `GET /api/v1/admin/sources/status` adds reason codes and counts for
  customer-level administrators.
- Connectors admin page: a "First sources" panel with a Connect action per source, a run status
  column with the reason in words, and a note on the access each source needs.
- Empty pages now say what is missing and link administrators to the Connectors page (others are
  told to ask an administrator), instead of a bare "no data" text or a placeholder.
- Runbook `docs/deploy/hosted-real-tenant.md` and the operator gate definition in
  `docs/evidence/PRP-139/README.md`. The gate is OPEN: nothing was run against Azure.
- Azure Monitor AI call telemetry reader (PRP-141): a new worker role `azure_monitor_ai` reads
  GenAI spans (model calls, tool calls, agent runs) from the Log Analytics workspace behind a
  workspace-based Application Insights resource, with the deployment's managed identity, through
  two fixed queries (`AppDependencies`, `AppRequests`). Each row becomes a metadata-only
  `TelemetryEvent` (ids, span kind, provider, model, outcome, duration, tokens, sampling,
  external agent id) and is posted to the ingest edge as a registered producer, so authorization,
  dedupe, the archive and PRP-137's agent identity resolution are the ones every source uses.
  Prompt, response and tool-call content and personal data are never selected (tested allowlist
  and denylist).
- Watermark per workspace and span table, a re-read overlap, and per-tick query and event budgets
  with run status reasons `query_budget_exhausted`, `event_budget_exhausted`, `rate_limited`,
  `stalled`, `ingest_failed`, `cloud_mismatch`, `refused_government_unverified`,
  `source_unreachable` and `partial_results`.
- Stored connector kind `azure_monitor_ai` (additive `connector_kind` enum value) configured from
  the admin Connectors page, with a Key Vault producer secret reference; the role idles until it
  is configured.
- The sources status summary now computes the Azure Monitor source from the role's run status
  instead of reporting it as not available in this release.
- Real-tenant mode starts the role with the other three connector roles; `hosted_real_tenant.py
  verify` checks row 4 (Azure Monitor) and `access-plan` names the Application Insights
  workspace.
- Runbook `docs/runbooks/azure-monitor-ai-telemetry.md`; operator live gate in
  `docs/evidence/PRP-141/README.md` (OPEN).
- App Service parameters `probeCosmosUrl`, `probeEventHubsHostPort` and `probeBlobHostPort`
  and Helm values `probes.cosmosUrl`, `probes.eventHubsHostPort`, `probes.blobHostPort` and
  `probes.required` set the API's `/readyz` dependency targets (`NS_PROBE_*`). With
  `probes.required: true` the chart refuses to render when a value is empty or names
  localhost (PRP-67, PR #451).
- Hosted smoke checks that an unauthenticated POST to the ingest edge answers 401.
- A refused `hosted_demo.py` run writes a `<date>-<command>-refused` evidence file (exit
  code still 2, nothing changed, identifiers withheld).
- `docs/deploy/hosted-demo.md` sections on probe settings and accepted exceptions
  (Log Analytics 1 GB daily quota floor, public Log Analytics endpoints, the two-pass
  identity restart).
- Contracts for the restored original scope (PRP-70), all additive inside `v1`: capability
  tags, capabilities and environment on catalog entities, `semver` on agent versions, and
  sensitivity categories and a residency geography on grounding sources.
- `EntityRevision` and `EntityRevisionDiff` contracts for version history and diff.
- Agent-match request, response and feedback contracts for the task-to-agent recommender.
- `map/v1` contract area with node facets and a topology-change marker.
- Framework ids `soc2_tsc`, `iso_27001_annex_a`, `gdpr`, `nist_800_53_r5`, `eu_ai_act` and
  `iso_42001` as mapping targets on compliance controls.
- Optional tool, service and MCP-server identity on the telemetry event (`schema_version`
  1.1.0).
- Structured-query filters on tag, capability, sensitivity category, residency region,
  residency geography and `contains_personal_data`.
- A curated, deterministic demo world for local development and CI (PRP-71): 32 named agents
  in four business domains with descriptions, tags, capabilities, owners and versions, plus
  services, tools, model deployments, an MCP server and data assets with classification,
  sensitivity categories and EU or US residency, connected by ownership, access, dependency
  and delegation edges. Generator profile `--profile demo-world`; ids and names are listed in
  `sandbox/demo/README.md`.
- Demo telemetry with tool, service and MCP-server identity on spans, delegation traces, four
  agents that exist only in telemetry, and one scripted incident (a failing service that
  degrades exactly its downstream agents), described by `incident-manifest.json`.
- `make demo-up`, `make demo-down` and `make demo-check`: the local real stack with the demo
  world and `infra/dev/demo-profile.env`, which turns on the producer store, the MCP server,
  the deployment scan, lifecycle in dry-run and archive-sourced recommendations against local
  backends, and a check that fails on an unexplained empty page.
- Stored feature settings are seeded for the demo profile through the same validation and
  audit as the settings route.
- Agent and tool matching (PRP-72): `POST /api/v1/recommendations/domains/{domain}/match` takes a
  task description and returns a ranked list of candidate agents and tools from the caller's
  scope. Each candidate carries a relative 0-1 score, a confidence value that is not a
  probability, and the contribution of every signal: capability and tag match, lexical
  relevance, graph proximity to named context entities, and historical success, latency and
  usage from the per-agent aggregates. Candidates without telemetry are flagged as cold start
  and their confidence is capped.
- Match feedback: `POST .../match/feedback` records an accept or reject per principal, match
  and candidate. Feedback from at least three distinct principals moves later rankings for
  similar tasks by a bounded amount (default 0.15 of score) that is shown in the explanation.
- `GET .../match/metrics` returns match, feedback, accept and reject counts and the acceptance
  rate for a window. The rate is null when there is no feedback.
- Container `recommendation_feedback` with a per-item TTL. It stores normalized task tokens and
  the principal pseudonym, never the task text.
- Settings `NS_MATCH_WEIGHTS`, `NS_MATCH_CANDIDATE_CAP`, `NS_MATCH_FEEDBACK_BOUND`,
  `NS_MATCH_MIN_PRINCIPALS` and `NS_MATCH_FEEDBACK_TTL_DAYS`, the optional `agent_matcher`
  readiness component, and the runbook `docs/runbooks/agent-match.md`.
- A 10,000-agent in-memory latency profile under `tests/load/agent_match_latency`. It measures and
  records; it is not a claim about Azure AI Search or Cosmos.
- Data access questions (PRP-73): `POST /api/v1/catalog/access/query` lists the in-scope agents
  with a `reads` or `writes` edge to named data assets, or to the assets matching a filter on
  sensitivity category, the personal-data flag, classification, residency region or region
  group. Each row carries the mode, edge status (asserted, inferred, curated), confidence,
  provenance, evidence ids and last-observed time. Rows are observed access, not entitlements.
- `POST /api/v1/catalog/access/dependents` lists the entities that depend on a failing service
  or tool, grouped by depth 1 to 5 with the relation path.
- `GET /api/v1/catalog/access/region-groups` returns the region groups for the caller's cloud.
  The groups `eu` (locations in EU member states) and `europe` (the Azure Europe geography
  list) are a point-in-time copy from Microsoft Learn in `region_groups.yaml`, empty for the
  Government cloud. They are location lists, not a legal determination.
- All three routes require `data.read`, derive scope only from the server identity and are also
  served under the `/catalog/access` alias. The query and dependents routes write one
  allowed-read audit record holding the domains read and the result count only.
- Page `/catalog/access` ("Data access") with the three questions, a dependents panel, a result
  table and a partial-result banner; a nav entry gated on `data.read`; the runbook
  `docs/runbooks/catalog-access.md`.
- The catalog projection infers `reads` and `writes` edges from telemetry `data_source_refs`
  that name a canonical `grounding_source` of the event's own cloud and customer (rule
  `data_source_ref`). Refs with unknown access, a foreign owner, a non-canonical id or another
  entity type are counted and skipped. An asset that is not in the catalog is quarantined with
  reason `asset_unresolved`; no asset entity is created. Setting
  `NS_WORKER_CATALOG_DATA_ACCESS_EDGES` (default true) turns the rule off.
- Core `neurosphere_core.catalog.graph.access` (`AccessEngine`, `AccessQuery`, `AccessResult`)
  for later map and copilot work to reuse.
- Live map topology backend (PRP-74). The viewport now returns `service`, `tool` and `mcp_server`
  nodes, and every node carries `facets` (entity type, environment, cloud, tags, lifecycle,
  health, error rate and count, request count, sensitivity, residency). The viewport takes
  repeatable `node_type`, `tag`, `environment`, `cloud` and `health` filters; an unknown value is
  422 `invalid_filter`.
- `GET /api/v1/map/domains/{domain_id}/search` scans the whole in-scope domain on the server and
  returns a bounded list with per-kind, health, environment and cloud counts, and a truncation
  reason when the scan cap or time limit stopped it. `GET .../neighborhood/{node_id}` returns a
  node and its direct neighbours. `POST .../impact` lists what depends on a node, grouped by
  depth 1 to 5. All three need `data.read` on the path domain.
- The realtime socket pushes a `topology` message (changed ids, change kinds, `refetch`) when the
  catalog adds, removes or changes a node or edge in a subscribed domain. Settings:
  `NS_MAP_TOPOLOGY_ENABLED`, `NS_MAP_TOPOLOGY_POLL_SECONDS`, `NS_MAP_TOPOLOGY_SCAN_PAGES`,
  `NS_MAP_SEARCH_SCAN_PAGES`, `NS_MAP_SEARCH_TIMEOUT_MS`, `NS_MAP_DERIVED_FAILING_RATIO` and
  `NS_MAP_DERIVED_DEGRADED_RATIO`.
- Runbook `docs/runbooks/live-map.md`.
- Page `/recommendations/find` ("Find an agent", Quality navigation, PRP-75): type a task and get
  the ranked agents and tools of the selected domain from the PRP-72 matcher, each with its score,
  relative confidence, cold-start label and a per-signal explanation table (observed or "no
  telemetry yet", weight, contribution), the related entities behind graph proximity, and links to
  the catalog entity and the map.
- Accept and Reject on every candidate post to the match feedback route; the decision shows only
  after the API confirms it, can be changed, and a failure keeps the previous decision.
- A metrics strip with matches, accepts, rejects and the acceptance rate ("no feedback yet" when
  there is none, never 0 percent), stated as an outcome to observe rather than a target met, and a
  metadata-completeness tile that shows "not available" until PRP-76's endpoint exists.
- Partial, cold-start, empty and error states; result count and partial state are announced in a
  live region. The task text stays in page memory only.
- Runbook `docs/runbooks/agent-match-ui.md`; mock API module
  `frontend/tests/mock-api/features/agent-match.ts`.
- Catalog version history (PRP-76): every catalog create, import, update, deprecate and
  recertify now records an immutable revision in a new optional `catalog_revisions` store.
  `GET /api/v1/catalog/versions` lists revisions newest first with gaps marked, and
  `GET /api/v1/catalog/versions/diff` compares two versions, calling out added and removed
  capabilities and tags. Entities written before this release show one `reconstructed`
  revision; no earlier version is invented.
- `POST /api/v1/catalog/edge-assertions` declares an owner (`owned_by`) or a data scope
  (`reads`, `writes`) as an audited edge with provenance `declared`. Only those relations
  are accepted, and a repeated assertion returns the same edge.
- `GET /api/v1/catalog/undeclared-agents` lists draft agents that telemetry discovered and
  nobody registered. `GET /api/v1/catalog/completeness` reports, for registered agents in
  the caller's scope, the share with an owner, a semantic version and capability tags.
  Ratios are `null` when there are no agents, and the numbers say nothing about quality or
  compliance.
- The registration form takes owner, tags, capabilities, environment, a semantic version
  (AgentVersion only, checked client-side and server-side) and data scopes, and reports
  each declared edge's result. Entity pages gain a History tab with a two-version diff.
  The new `/catalog/undeclared` page offers Register for each draft, and the catalog
  explorer shows a completeness tile. The find-an-agent page now shows the completeness
  percentage.
- Runbook `docs/runbooks/catalog-registration.md`.
- Live map filter bar for node type, tag, environment, cloud and health, kept in the URL and shared with the table view (PRP-77, PR #405).
- Live map search box that jumps to any node: server search, neighbourhood merge under the 2000-node client cap, camera centring (PRP-77, PR #405).
- Incident view: "Show impact" (shortcut `i`) highlights every dependent of the selected node with a ring and a text list by depth (1 to 5), recomputes live when health or topology changes, and starts by itself when the selected node turns failing (PRP-77, PR #405).
- Map table parity: the same filters, search and impact toggle, plus kind, environment, cloud, health, error-rate and depth columns (PRP-77, PR #405).
- Own shapes and labels for service, tool and MCP server nodes, and an error-rate size option (PRP-77, PR #405).
- Interaction-latency measurement `frontend/tests/e2e/map-latency.spec.ts` and evidence file `docs/evidence/G07/map/interaction-latency.json` for the supported 2000-node view (PRP-77, PR #405).
- Copilot tools (PRP-78): `graph_query` (bounded structured graph read: depth 3, 100 nodes, 300
  edges, 50 start ids, `grants_access_to` excluded), `get_timeline` (changes, metric shifts and
  recommendations over 5 to 1440 minutes, 100 entries, `sections_omitted` for sections the caller
  cannot read) and `recommend_agent` (at most 5 domains). Each rechecks the caller's scope per
  call and writes one `copilot.tool_call` audit record (outcome allowed, refused or failed;
  arguments and rows never recorded).
- A `progress` SSE event on the message stream and a progress line in the copilot dock.
- Recorded demo model: `NS_COPILOT_MODE=recorded` (local only, `misconfigured` elsewhere) replays
  five scripted demo questions and answers extractively from real tool results, labelled
  synthetic in `GET /api/v1/copilot/status` and in the dock ("Recorded demo model, not AI").
  The demo profile turns it on (`NS_DEMO_COPILOT_MODE=recorded`); the demo check requires a ready,
  synthetic status and one cited answer. Runbook: `docs/runbooks/copilot.md`; the first real-model
  turn with the new tools is OPEN (PRP-64).
- Hosted profile `everything-on` (PRP-82). It is a new `hostedProfile` parameter on
  `infra/demo/main.bicep` and `infra/appservice/main.bicep`. The default `baseline` renders
  exactly as before. `everything-on` switches on the following on top of the real-tenant mode:
  - the recommendations worker on the archive source;
  - the connector roles;
  - Azure AI Search, when a search service is named;
  - the MCP server on the API host;
  - deployment scan and lifecycle dry-run;
  - the copilot on an approved endpoint.
- The template refuses `everything-on` at what-if if any of these hold: an empty copilot
  endpoint, copilot mode `disabled`, demo data mode, or the synthetic `synthco` customer.
  Nothing is seeded into a hosted environment.
- `hosted_demo.py plan` and `deploy` take `--hosted-profile`, `--search-provider` and
  `--search-service`. They refuse the same combinations before any Azure call.
  `deploy-hosted.yml` passes the repository variables `NS_HOSTED_PROFILE`,
  `NS_HOSTED_SEARCH_PROVIDER` and `NS_HOSTED_SEARCH_SERVICE` only when they are set.
- A signed-in navigation walk, `frontend/tests/hosted/hosted-nav-walk.spec.ts`, which an
  operator runs; it does not run in CI. It opens every navigation entry and every manifest
  route, and records `nav-walk.json`, `build.json` and `copilot.json`. It fails a page in any
  of these cases:
  - it shows an error;
  - it shows a "not configured" message;
  - an API call answers with an unexplained 4xx/5xx;
  - it shows an empty state while its source is connected;
  - it shows no rows and no recorded reason.

  An offline test fails when a manifest route has no expectation.
- `scripts/gates/hosted_profile_evidence.py`, an offline validator for
  `docs/evidence/hosted/<date>-<image-tag>/`. It fails when:
  - a file holds a token, key, host name, GUID or resource id;
  - the walk is incomplete;
  - a `seed.json` is present;
  - the served entry-asset hash differs from the hash in the deployed frontend image, so a
    stale site cannot pass. Its `image-build` subcommand extracts that hash.
- Operator runbook `docs/deploy/hosted-everything-on.md`. No step in it was run by this
  change; the deploy, the signed-in walk and the live copilot turn stay open until an
  operator runs them.
- Governance contracts (PRP-99), all additive inside `v1`. These are wire contracts only:
  nothing stores, routes or enforces them until PRP-100 to PRP-109 ship, and content
  capture stays off by default.
- Opt-in content channel: a transient `ContentEnvelope` and a secret-free `RedactedContent`
  whose text is rejected when it contains a known credential format; the telemetry
  `payload_ref` gains metadata-only capture fields (`schema_version` 1.2.0).
- `interactions/v1` contract area: detection findings, the metadata-only interaction record,
  capture policies (redact by default, 90-day retention by default), access purpose and
  export manifest.
- `policy/v1` contract area: policy definitions with nine typed rule kinds and no expression
  language, violations, exceptions, the policy decision request and response, and
  enforcement bindings (audit mode by default).
- `notifications/v1` contract area: channels (endpoints held only as Key Vault secret
  references), subscriptions and delivery records with no recipient address or body.
- Agent-version approval state, the `approval_state` query field, six governance write
  actions on connector manifests, eleven estate connector kinds, three admin config kinds,
  three system settings and the privileged, time-bound `interaction_investigator` role (no
  permissions until PRP-104).

### Changed
- Agent, model and domain latency and error series still count `model_call` spans only; the
  realtime map delta still shows agent and model nodes only until the map gains tool and service
  node kinds (PRP-74, PRP-77).
- The lifecycle engine honours a per-record `expires_at` when it is earlier than the class
  rule's maximum retention; minimum retention and legal holds still win.
- `cryptography` and `jsonschema` are direct dependencies of `packages/core`.
- The ingest router passes the request correlation id to the traces and events ingest paths.
- The viewer, analyst, domain steward, admin and security auditor roles hold `govpolicy.read`;
  domain steward and admin hold `govpolicy.manage`.
- Publish and retire draft a `governance_policy_publish` action intent; it stays advisory ("no
  supported write connector") until the PRP-108 platform-control target exists.
- `scripts/gates/hosted_demo.py plan` and `deploy` now require `--data-mode`, and `--customer-id`
  reaches both the generated parameters and the registration. The `deploy-hosted.yml` pipeline
  reads the mode from the repository variable `NS_HOSTED_DATA_MODE` and fails when it is unset.
- `scripts/gates/hosted_demo_seed.py` requires `--demo-environment <deployment id>` and refuses a
  real-tenant registration, so a real environment cannot be re-seeded with synthetic data.
- **Helm upgrade note:** the chart now requires `env.NS_ENV` (like `env.NS_CLOUD`); a release
  whose values do not set it fails to render. Set `prod` for a hosted install, `local` only for a
  dev cluster. Before this, an install without it ran as local and probed the emulators on
  localhost (#452).
- App Service sites build their app settings with unique names, so a key repeated in
  `apiAppSettings` (or the workers and frontend equivalents) overrides the generated value
  instead of appearing twice (#454). The Helm `probes.required` localhost check matches the
  host exactly (`localhost`, `127.0.0.1`, `::1`).
- A hosted teardown that leaves the resource group for the platform (the Defender system topic
  is still live) now reports `PARTIAL` and exits 4; run teardown again later to finish (#453).
  Hosted smoke and az error output also withhold the known resource group, site, subscription,
  deployment and tenant names.
- Outside `NS_ENV=local`, `/readyz` reports `probe_unconfigured` for an unset
  `NS_PROBE_*` setting instead of probing the emulator on localhost. Local behaviour is
  unchanged.
- App Service sites emit `publicNetworkAccess: Enabled` explicitly, so a redeploy resets
  a site someone set to `Disabled`.
- Hosted teardown classifies the Defender for Storage Event Grid system topic of the demo
  storage account as `platform_managed`: it is never deleted by the script, the storage
  account is deleted, and the resource group is left until the platform removes the topic.
  Unknown foreign resources still refuse.
- `hosted_demo.py plan` and `deploy` refuse a budget start date that is not the first of a
  month (`yyyy-MM-01T00:00:00Z`; a bare `yyyy-MM-01` is completed).
- Hosted smoke: the `/readyz` not-proxied check needs exactly 404 on `/readyz` and
  `/readyz/`, the `HealthCheckStatus` read retries up to three times, and az error text is
  scrubbed with a word allowlist.
- Removing hosted register rows also deletes them from the Cosmos register.
- The additive-only contract baseline was refreshed and its exception list is empty.
- `docker-compose.yml` forwards the demo profile's settings when they are exported and lets
  the evaluation pilot domain be overridden. Defaults are unchanged, so `make stack-up` and a
  plain `docker compose up` behave as before.
- In the demo world only, the seed grants the signed-in operator each persona role over the
  demo domains so one sign-in opens the role-gated pages.
- Not part of the demo profile: the copilot stays off until PRP-78 ships the recorded mode,
  write-target apply stays advisory locally (the management host cannot be pointed at a
  loopback fake), and the demo world is never loaded into a hosted environment.
- Matching is a recommendation only. It is lexical, uses untuned default weights, and never
  invokes or changes an agent. Tools without a domain are not candidates.
- Every access answer is bounded and says so: fixed server ceilings on assets scanned,
  accessors, depth and time that a request can only lower, and `truncated`, `truncated_reason`
  and `assets_scanned` on every response.
- An asset with no recorded sensitivity, classification, region or personal-data value is
  reported as not assessed, and only when asked for. It is never counted as a match or as a
  non-match.
- A `residency_regions` filter value that is not a known region of the caller's cloud is a 422
  `unknown_region`. A request body that carries customer, cloud or domain scope fields is
  refused with 422.
- Known limits of this release follow.
- Telemetry that names assets with a `data_asset` type segment produces no inferred edges;
  only `grounding_source` ids do.
- Evidence ids are shown as text; there is no evidence link target yet.
- Asset filtering is an application-side bounded scan. Its Cosmos request-unit cost is not
  measured, and visual baselines for the new page are not captured.
- A service, tool or MCP server with no measured subject point gets an inferred health from its
  failing dependents, flagged `health_inferred` and never `ok`. The `health` filter matches
  measured health only.
- Model deltas on the realtime socket now carry the viewport's deployment ids; with the topology
  switch off they are dropped.
- Known limits: topology changes beyond `NS_MAP_TOPOLOGY_SCAN_PAGES` pages are not notified. The
  viewport stays bounded at 2000 nodes and 5000 edges; the map is not claimed to meet the
  50k-node or 200 ms criterion.
- A catalog save whose revision write fails still succeeds and returns
  `X-NeuroSphere-Warning: revision_write_failed`; the header is now exposed through CORS.
- Under an `enforce` registration policy, creating or importing an AgentVersion as `active`
  without approval is refused with `registration_blocked`. `audit` and `off` modes are
  unchanged.
- A semantic version that does not parse is refused with `invalid_version_label`.
- The demo settings seed no longer stores the placeholder `copilot` row when the demo copilot mode
  is `recorded`, and the demo check reports `switched_off` instead of `pending_prp_78` when an
  operator disables the demo copilot.
- The additive-only contract baseline was refreshed and its exception list is empty.

### Fixed
- The scripted demo incident now shows in the dashboards: a failed call to the outage service
  abandons the model call that was waiting on it, which is the span kind the aggregates count.
  Before, every domain showed an hourly error rate of zero.
- The recommendations worker role no longer restarts on every tick when an archived cost
  record carries an unreported token count.
- `make demo-up` no longer leaves the workers unhealthy a few minutes after it finishes: the
  closing catalog seed container seeds the same profile as the rest of the stack.
- The seed publish waits and retries when the Event Hubs emulator throttles it, and
  `make demo-check --wait-seconds` waits for a domain whose error series is still draining.
- The map now refetches when the server pushes a topology change, so new agents and edges appear without a reload (PRP-77, PR #405).
- A live delta that omits a metric no longer blanks the last known value, and model nodes now update live (PRP-77, PR #405).

### Security
- The frontend edge image moves to `nginxinc/nginx-unprivileged:mainline-alpine` (nginx 1.31.7),
  which fixes six High nginx advisories present in the stable 1.30.6 base; the time-boxed scanner
  exceptions for them are removed (PR #410).
- Security suite `tests/security/content_redaction` proves no matched text reaches logs,
  exceptions, `repr` or output (including hashes, encodings and length hints) and that every
  injected fault fails closed.
- Captured content never reaches the copilot or MCP (GD-3): structural import and tool-list
  tests, and canary tests over logs, audit records, SIEM events and the OpenAPI examples.
- Every content read and export is refused with a denial record for admin, security auditor,
  steward, analyst, viewer, an expired investigator and an investigator of another domain,
  customer or cloud.
- A replay span body comes only from the record the trace assembly shows for that span (same
  trace, first record per span id), never from another interaction's pointer.
- Pin self-approval prohibition for all five governance kinds regardless of stored review-policy overrides.
- Clear forged AgentVersion approval on ordinary create/import and preserve stored approval on PUT. Registration enforcement on ordinary lifecycle activation remains deferred to PRP-76; no universal activation enforcement or external-system effect is claimed.
- The hosted sandbox seed and grant scripts end Azure, httpx and OS errors with a one-line
  `REFUSED` or `FAILED` message naming only the exception type, never a traceback or the
  error text. A malformed Key Vault response is refused cleanly.
- The hosted sandbox credential guard refuses when `AZURE_CLIENT_SECRET` is set; hosted
  access is Entra only (use `az login`).

## [0.1.0-rc.5] - 2026-11-18

Entra-based administrators (PRP-138, decision D20). Contracts are unchanged; no migration.

### Added
- **auth:** Entra role mapping. The deployment setting `NS_AUTH_ROLE_MAPPINGS` maps Entra app
  role values (the `roles` claim) and, optionally, group object ids (the `groups` claim) to
  NeuroSphere roles at request time, so the first administrator needs no script. Off by default,
  bound to one tenant and audience, delegated user tokens only; each mapped role expires with the
  token and nothing is written to the policy store (#330).
- **api:** `GET /api/v1/me/access` shows a signed-in caller their own roles and whether each came
  from an Entra app role, an Entra group or the policy store (#330).
- **api:** `GET /api/v1/admin/identity/role-mapping`, a read-only view of the effective mapping
  for holders of deployment-wide `policy.manage` (#330).
- **admin:** read-only "Entra role mapping" and "Your access" panels on the Identity page (#330).
- **audit:** operation `identity.claim_role_applied`, written once per token when a mapped role
  is applied; a failed audit write refuses the request (#330).
- **gates:** operator script `scripts/gates/entra_admin_mapping.py` (`plan`, `apply`, `verify`)
  and runbook `docs/runbooks/entra-role-mapping.md` (#330).
- **infra:** hosted demo parameter `entraRoleMappings` and `hosted_demo.py
  --entra-role-mappings-file`, validated before any Azure call (#341).
- **ci:** `deploy-hosted` passes the mapping when the environment variable
  `NS_HOSTED_ENTRA_ADMIN_APP_ROLE` is set; unset leaves the mapping off (#341).

### Changed
- **authz:** a 403 for a missing permission now names it ("this operation needs
  `<permission>`"); the Admin console forbidden state shows that text and the caller's own
  access (#330).
- **auth:** group overage tokens (`hasgroups` or `_claim_names.groups`) are flagged on the
  verified claims and their group list is ignored; no Microsoft Graph call is made (#330).

### Security
- **auth:** token role and group claims remain non-authoritative unless a mapping is
  configured. Startup fails closed on an invalid mapping (`role_mapping_invalid`) or one bound to
  another tenant or audience (`role_mapping_binding_mismatch`) (#330).
- **security:** time-boxed scanner exception for four OpenSSL advisories in the Alpine base
  images (CVE-2026-95692, CVE-2026-107496, CVE-2026-95691, CVE-2026-88823 on `libcrypto3` and
  `libssl3`), accepted by the owner until 2026-12-02; no fixed package existed and their
  exploitability in these images has not been assessed (#340).
- **security:** time-boxed exception for the picomatch ReDoS advisory, dev tooling only, until
  2026-12-17 (#325).
- **security:** the frontend image ships nginx 1.30.6 with five known High advisories
  (CVE-2026-113425, CVE-2026-121810, CVE-2026-123007, CVE-2026-123633, CVE-2026-123634; fixed in
  nginx 1.30.7). The pinned `nginx-unprivileged` base image had not published the fix. Accepted
  by the owner until 2026-11-26; which of them apply to the shipped nginx configuration has not
  been assessed. 0.1.0-rc.4 carries the same nginx version.

## [0.1.0-rc.4] - 2026-11-17

Same product content as 0.1.0-rc.3. Use this candidate instead: v0.1.0-rc.3 was never
completed (three of its four images are unsigned and no release was created) and must not
be deployed.

### Fixed
- **release:** the image signing job no longer stops on the SBOM attestation payload; the
  verify steps keep the exit status and discard the payload output.

## [0.1.0-rc.3] - 2026-11-16

### Added
- **prp-62:** AWS Bedrock reference connector (metadata only) (#317)
- **prp-61:** configuration detections and shadow-AI discovery (#318)
- **prp-63:** delivery pipeline to the hosted environment (#316)
- **prp-51:** composition and API hygiene (#319)
- **prp-60:** search indexing hardening (#311)
- **prp-55:** real deploy apply through the action executor (#314)
- **prp-58:** hosted data path switches, connector RBAC and G04 gate script (#312)
- **prp-57:** admin console data sources, pricing and feature settings (#313)
- **prp-59:** deploy and Government follow-ups (#307)
- **prp-56:** compliance control library and evidence bundles (#308)
- **prp-54:** write targets from stored configuration (#310)
- **prp-53:** admin console identity, domains, system status and audit search (#309)
- **prp-52:** CI and infrastructure hardening (#302)
- **prp-50:** connector SDK and data-path follow-ups (#300)
- **prp-49:** per-agent aggregates and map node metrics (#301)
- **prp-45:** system status, first-run checklist and stored feature settings (#303)
- **prp-46:** cost-center attribution and ingest follow-ups (#296)
- **prp-44:** platform configuration (domains, budgets, price sheets, review policy) (#297)
- **prp-48:** authorization and audit-chain hardening (#299)
- **prp-47:** frontend shell fixes and test infrastructure (#298)
- **prp-43:** catalog hardening and relationship review queue (#292)
- **prp-42:** connector configuration with credential references (#293)
- **prp-41:** ingest producer registry with show-once secrets (#290)
- **prp-40:** audit search, export, denials view and Event Hubs SIEM sink (#291)
- **prp-18:** bulk map edges, replay guard, gateway cadence, map nits (#280)
- **prp-21:** admission wiring, federation hardening, FinOps t-band, pilot re-run (#282)
- **prp-15:** archive series source, held-out measurement and #133 race fixes (#281)
- **prp-39:** identity admin API and block-until-lifted revocation (#283)
- **prp-65:** admin permissions, policy write repository and admin_config store (#277)
- **prp-23:** data lifecycle runtime, dry-run by default (#276)
- **prp-11:** analytics adapters runtime, product executor, Synapse windowed quantile (#275)
- **prp-38:** real stack stack-up order, seed fixes and real-stack CI workflow (#278)
- **prp-68:** changelog fragments and INDEX freshness check (#270)
- **prp-37:** admin v1 contracts, cost tags, query entities, error codes and manifest caps (#273)
- **docs-assistant:** publish image on release, compose profile and operator runbook
- **docs-assistant:** Azure OpenAI model client with abstention and 503 model_unavailable
- **connector-sdk:** write-connector contract-kit profile (PRP-09 r2 item 14)
- **workers:** billing_export role feeds reconciliation (PRP-09 r2 item 12)
- **workers:** foundry_discovery role (PRP-09 r2 item 11)
- **otel-connector:** harden otel-generic (#49) and compose the collector (PRP-09 item 10)
- **catalog:** reason-code picker, shared stale confirm, entity create and edit (PRP-31 item 10)
- **catalog:** optional closed reason_code on deprecate and recertify (PRP-31 item 9)
- **ui-adapters:** domain-path catalog entity create and update (PRP-31 item 13)
- **evaluation:** point-read get_result on evaluation stores (PRP-19 r2 item 16)
- **runtime:** close PRP-05 audit gaps (telemetry, worker roles, readiness) (#184)
- **gates:** G17 --tag option for resource group tag policies
- **frontend:** gateway observe UI and Grant/McpServer catalog renderers (PRP-33 item 7, closes #147)
- **prp-33:** wire NS_GATEWAY_POLL_METRICS_APP_ID into gateway_poll
- **prp-33:** query App Insights customMetrics for gateway cost-center attribution
- **workers:** gateway_poll joins all as a safe no-op when unconfigured
- **actions:** run review-reconcile sweep in the actions role; scope kill switch to control domain
- **actions:** review-reconcile sweep for stale and orphan maker-checker items
- **auth:** close PRP-06 composed-app audit gaps (D1-D5) (#172)
- **ingest:** wire compose workers for ingestion and add synthetic price table
- **runtime:** compose search/write env, runtime-composition runbook and smoke test (PRP-35 item 5)
- **actions:** register write targets from settings in API and workers (PRP-35 item 4)
- **seed:** compose catalog seeder, local-only and idempotent (PRP-35 item 2)
- **search:** NS_SEARCH_PROVIDER catalog search backend and indexer (PRP-35 item 3)
- **ingest:** dev producers file for compose, Helm producers mount, runbook (PRP-35 item 1)
- **video:** PRP-27 captioned explainer video render (local, zero cost) (#163)
- **marketing:** local zero-cost render backend for the explainer video (PRP-27)
- **video:** guarded render entry point with stub backend, captions, spend cap
- **marketing:** add asset manifest and path test (PRP-26 item 4)
- **marketing:** PRP-26 item 1 walking deck source, PPTX and claims lint
- **marketing:** persona demo scripts and feature-to-persona map (PRP-26 item 2)
- **marketing:** explainer video storyboard, script and claims source (PRP-26 item 3)
- **docs-assistant:** public docs assistant service (PRP-25 item 4)
- **docs:** PRP-25 item 1 docs site (ADR-0008, mkdocs.yml, Pages workflow)
- PRP-31 missing UI surfaces (12 routes + UI adapters) (#150)
- **apim:** PRP-34 item 10 wiring and hand-offs
- **frontend:** PRP-34 item 8 manage UI (plan preview, mode switch, publish buttons)
- **gates:** PRP-34 item 9 G17 manage live gate script (not run, OPEN)
- **apim:** PRP-34 item 6 MCP server publish and unpublish
- **prp-34:** item 3 model swap via APIM backend, canary probe, worker wiring
- **prp-34:** grant publish and unpublish (item 5)
- **apim:** PRP-34 item 4 budget_cap_change on grant targets
- **gateway:** PRP-34 item 2 manage-mode switch and write preflight
- **contracts:** admit gateway write action kinds in connector manifests (PRP-34 item 1b)
- **connectors:** PRP-34 item 1 APIM gateway write connector core
- **infra:** PRP-34 item 7 APIM v2 SKUs, created-only diagnostics, optional MCP front
- **api:** gateway plane builder in the runtime composition (PRP-33 item 9)
- **workers:** gateway_poll role feeds APIM gateway logs through the ingest API (PRP-33 item 4)
- **gates:** G17 APIM observe live gate script, evidence README and gate row (PRP-33 item 8)
- **gateway:** observe-mode APIM gateway registry, preflight and inventory (PRP-33 item 6)
- **contracts:** Grant and McpServer catalog contracts, grants_access_to relation, grant permissions (PRP-33 item 5)
- **connectors:** APIM gateway and MCP log source kinds in the Azure Monitor connector (PRP-33 item 3)
- **core:** APIM gateway suffix and ARM client factories (PRP-33 item 2)
- **capabilities:** APIM tier and feature matrix rows (PRP-33 item 1)
- **gates:** hosted_demo deploy --resume-failed recovers ownership after a failed S3

### Changed
- **catalog:** type the service reason_code as the closed ReasonCode literal

### Fixed
- **docs:** publish the theme assets and brand the docs site
- **docs:** keep the release DoD checklist internal
- **images:** copy foundry and azure-billing connectors into every uv --frozen image
- **connectors:** keep _tracked type-transparent so write connectors satisfy WriteConnector
- **workers:** billing_export posts closed billing months only (PRP-09 r2 item 15)
- **connector-sdk:** harden Python and TS SDKs (PRP-09 r2 item 9, #48, #50)
- **connector-sdk:** strict write-verify semantics (PRP-09 r2 item 8, #47)
- **azure-monitor:** hold watermark on truncated slices, keep slices on 429 (PRP-09 r2 item 7, #46)
- **egress:** absolute nslookup names; label-based audience check (PRP-20 r2 item 7)
- **capabilities:** refuse Government regions outside the evidence-backed set (PRP-20 item 5)
- **gates:** confine G01 --evidence-dir to the evidence root (#101)
- **gates:** G02 profile teardown survives timeouts and bad JSON; add approved-path tests (#99)
- **frontend:** forecast 409 unavailable state and real-stack spec fixes (PRP-31 item 15)
- **audit:** source-qualified per-domain audit chains (PRP-31 item 14b)
- **copilot:** evidence reader fails closed on store errors (PRP-19 r2 item 9 rework)
- **deploy:** regenerate API reference, keep apply prompts out of empty-state audit (#188)
- **gates:** G17 live-run defects found across eight real attempts; record partial result
- **prp-33:** register /gateways/detail in route-count test, call map and demo audit
- **deps:** bump oauthlib 4.0.0 to 4.0.1 for CVE-2026-49272 (HIGH)
- **mcp-client:** harden SSRF, host normalisation, credential headers and auth errors (#112)
- **mcp:** scope-derive MCP listings, answer metadata preflight, window derived draft keys
- **mcp:** audit sync revocations and blocked names, bound admin list, bind /mcp exemption (#113)
- **workers:** actions role sweep must be customer-scoped, never unscoped
- **actions:** customer-level kill switch and resumable rejections (PRP-17 close-out)
- **ingest:** regenerate API reference, pin price-table mount, document v2 id upgrade
- **ingest:** restrict invoiced to billing sources, collision-safe ledger ids, request id check
- **ingest:** harden normalizer ids, watermark, cloud default and duplicate metric
- **prp-35:** satisfy single-executor-path and no-commercial-host guards
- **prp-35:** copy foundry-actions into production api and workers images
- **frontend:** drop entrance motion on the governed-change confirm dialog
- **prp-26:** do not attribute reconciliation demo to Auditor role
- **marketing:** make storyboard pass the shared claims lint (PRP-26)
- **prp-25:** CI findings - image build context, CodeQL, gitleaks fixture
- **docs-assistant:** clear pyright errors and refresh licence register (PRP-25)
- **codeql:** clear the three PRP-34 error alerts
- **prp-34:** close the three full-suite regressions found by verify-gates
- **apim:** judge the pool canary within the priority group; pass mode in grant tests
- **gateway:** mode route needs only scoped action.propose (PRP-34 item 2 rework)
- **apim:** restore found resources after a lost update or delete response
- **infra:** PRP-34 item 7 rework: diagnostics dependsOn apim, keep Authorization on own MCP front
- resolve CodeQL error and warnings on PRP-33 code
- **ci:** PRP-33 CI follow-ups: copy azure-monitor connector into images, gitleaks fixtures, viewer grant.read
- **api:** gateways container in the registry and one meaning for auto (PRP-33 item 9)
- **gates:** keep G17 evidence dir inside the repo unless overridden (Snyk CWE-23)
- **demo:** point the API /readyz probes at the real private hosts
- **gates:** deploy passes copilotMode via --copilot-mode (default disabled)
- **demo:** copilotMode param defaults to disabled; smoke uses PT5M and reports az errors
- **gates:** live-run fixes for hosted demo (role ids, KV ref refresh, register-bound revoke)
- **frontend:** let trace tree items take their accessible name from content
- **gates:** resume NIC ownership requires the exact <pe>.nic. prefix
- **infra:** demo endpoint outputs read module outputs, not out-of-template references

### Security
- **security:** gitleaksignore the OTel collector endpoint false positive
- **security:** ignore four unfixable sqlite-libs High CVEs in the Alpine base (#170)
- **security:** allow the two APIM child modules without a publicNetworkAccess switch (PRP-34 item 7 follow-up)

### Unclassified
- PRP-19 round 2 item 15: loop test cites a seeded evaluation result via get_result
- PRP-19 round 2 item 15: copilot real-stack loop test and G12 evidence
- PRP-19 r2 item 12: harden outbound redaction (phones, addresses, credentials, call ids)
- PRP-19 round 2 item 8: Commercial copilot matrix rows, compose passthrough, copilot runbook
- PRP-19 r2 item 13: chat UI fixes (error terminal, first-token clock, selection provider, status)
- PRP-19 round 2 item 11: reports hardening
- PRP-19 round 2 item 10: query_spec on chart events and GET /copilot/status
- PRP-19 round 2 item 9: store-backed copilot EvidenceReader wired in the builder
- PRP-19 r2 item 14: propose_action evidence refs must resolve; empty in filters refused
- PRP-16 round 2: evaluation audit gap closure (items 7-15) (#200)
- PRP-10 round 2: catalog audit gap closure (items 8-13) (#192)
- PRP-34 audit gap closure: recorder wiring, plan steps in confirmation dialog (#191)
- PRP-08 audit gap closure: scan enablement, audit/consent, apply + uninstall preview, UI step (#186)

_177 maintenance commits omitted._

### Release notes by change (curated entries moved from Unreleased)

### Added
- Contracts revision for the control plane (PRP-37, PR #273): new `admin/v1` schema family (credential reference, admin config documents, role, domain and grant change requests, revocation, producer, connector, domain, spend budget, price sheet, review policy, system setting, first-run checklist) with generated bindings and a no-credential-values walker; `CostRecord.tags`; structured query entities `grant`, `mcp_server` and relation `grants_access_to`; error taxonomy 1.1.0 (`not_found`, `method_not_allowed`, `payload_too_large`, `internal_error`) with core error classes; connector manifest caps; additive-only baseline test. API emission of the new codes is tracked in #272.
- Tracker and docs truth-up (PRP-36, PR #271): README, decision D1 and the master index now say the repository is public and cover waves W11 to W21; gate register, threat-model rows and test paths corrected; new `docs/dev/env-example-process.md`; the pre-commit hook regenerates `PRPs/INDEX.md`.
- Connector runners and SDK hardening (PRP-09 round 2, PR #221):
  - New worker roles, both part of `all` and idle until configured:
    - `foundry_discovery`: creates draft catalog entities if they are absent, and never overwrites curated ones.
    - `billing_export`: posts closed-month invoiced cost through the ingest edge to the reconciliation `billing` source. The open month is held.
  - Opt-in `otel` compose profile running the OpenTelemetry Collector (0.165.0) with body attributes dropped.
  - Contract-kit conformance for all six reference connectors, with a new write-connector profile.
  - Operator CLI `scripts/connectors/billing_variance.py`.
  - Fixes:
    - #46: Azure Monitor no longer skips truncated slices.
    - #47: strict `WriteConnector` verify.
    - #48 and #50: SDK hardening.
    - #49: OTel edge cases.
  - G04 stays OPEN (no live provider run).
- Docs site and public docs assistant audit-gap closure (PRP-25 round 2, PR #223):
  - GitHub Pages enabled; https://fgarofalo56.github.io/neurosphere/ now publishes the adopter set (runbooks, walkthroughs, API/SDK/MCP reference, operations, security runbooks, release, connectors, architecture and gates). Evidence, validation and internal planning stay unpublished.
  - The site was unstyled since it first shipped (`exclude_docs: /*` also dropped the theme's CSS/JS). Fixed and branded with the product palette; the docs workflow now fails if theme assets are missing.
  - Docs assistant: Azure OpenAI v1 model client (keyless Entra or key read from a named env var, per-cloud endpoint allowlist, no tools, abstains with `ABSTAIN`, 503 `model_unavailable` on model failure). Image published by `release.yml`; opt-in `docs` compose profile on 127.0.0.1:8091; operator runbook.
  - Live smoke against a throwaway gpt-5-nano deployment passed (evidence under `docs/evidence/PRP-25/`). An automated clean-room install run is recorded; the human new-user test stays OPEN.
- Government sovereign profile audit-gap closure (PRP-20 round 2, PR #216):
  - Government deployment profiles accept only usgovvirginia, usgovarizona and usgovtexas. DoD and unknown regions are refused with a `capability_unavailable` reason.
  - Government audiences recorded from Microsoft Learn on 2026-11-12:
    - AI Search: `https://search.azure.us`.
    - Event Hubs: `https://eventhubs.azure.net/` (the same in every cloud; a token audience, not an egress host).
    - Cosmos DB: still not verified.
  - Hostname (FQDN) egress enforcement is recorded as a customer firewall control and stays OPEN.
  - CI runs the Government helm/az static tests (it fails, not skips, when a tool is missing). A new `egress blocked (compose probe)` job proves 40 Commercial hosts neither resolve nor connect from the isolated compose network. This is static and compose proof only; the in-cluster proof stays OPEN.
  - G02 profile scripts always issue the resource-group delete, even after a cleanup timeout. G01 gate `--evidence-dir` paths are confined to the evidence root.
  - No FedRAMP authorization, ATO or parity is claimed. Live Government runs stay OPEN because there is no Government subscription.
- UI surfaces audit-gap closure (PRP-31 round 2, PR #204):
  - Catalog entities can be created and edited from the UI (`catalog.curate`). This uses new `POST`/`PUT /api/v1/catalog/domains/{domain}/entities` adapters that stamp cloud, customer, domain and id server-side. A body carrying a server-owned key gets 422.
  - Deprecate and recertify take an optional closed `reason_code`, which is stored in the audit record. There is no free text.
  - Stale-agent confirm goes through the shared governed-change dialog.
  - Audit chains are source-qualified, so domains whose source is not `catalog` (for example `sandbox`, `neurosphere`) can now be audited. Catalog chains are unchanged. Domains that share a name across sources no longer share a chain.
  - A forecast with no price version shows "Forecast unavailable: <reason>" instead of "try again".
  - A real-stack integration loop covers every UI-surface mutation and the auditor flow. The real-stack browser spec covers all 41 manifest routes, and the a11y matrix checks `/audit` as an auditor.
- Copilot audit-gap closure (PRP-19, PR #202):
  - Commercial gpt-4.1-mini capability rows: Global Standard in 9 Americas regions and Data Zone Standard in 7 US regions. These record availability only, with no authorization claim. A Commercial approved endpoint is now enabled by the matrix instead of being disabled.
  - Compose passes `NS_COPILOT_*` through and still defaults to `disabled`. A new `docs/runbooks/copilot.md` covers setup.
  - Copilot answers cite real recommendation, evaluation-result and catalog records with freshness, through scoped point reads that fail closed. `EvaluationStore.get_result` is new.
  - A chat chart can be saved as a report: the `chart` event carries the exact query that filled it.
  - New `GET /api/v1/copilot/status`. The chat shows "not configured" with a reason instead of "try again".
  - Reports require `If-Match` on share, unshare and request-publication. They emit audit events for run, share, unshare and publication, and normalize principal ids.
  - Redaction now masks phones, street addresses and credential phrasing.
  - `propose_action` refuses evidence refs that cannot be resolved, and empty filters are refused.
  - Proved on the compose emulators with the real endpoint adapter over recorded provider streams. The live model run is still OPEN. Nothing was deployed.
- Evaluation audit-gap closure (PRP-16, PR #200): the evaluation worker now runs the offline pilot and calibration on a
  schedule, opens HITL `evaluation_dispute` review items for a seeded calibration sample (approve = the judge was wrong,
  reject = the judge was right) and turns decisions into human labels; reviewers see the item, the verdict and the
  rubric (`GET /api/v1/evaluation/domains/{domain}/calibration-samples`, restricted content withheld); an
  `EndpointJudge` for approved chat-completions endpoints (`NS_WORKER_EVAL_JUDGE=endpoint`, cloud-checked, unreadable
  usage charged at the full reservation; the live G16 run is still OPEN); sandbox telemetry carries a classification;
  `/quality` reads a bounded window and flags truncation; the Commercial Foundry base capability row is verified
  (availability only, no authorization claim). Proved on the compose emulators with synthetic data (pilot grounded rate
  0.719, 95% interval [0.546, 0.844], a pilot-set target, not a guarantee); nothing deployed.
- Catalog audit-gap closure (PRP-10, PR #192): the catalog projection now creates the agent, model-deployment and
  tool entities a trace references, so a real stack's catalog fills from telemetry (proved on the compose emulators
  through the ingest edge); lock-expiry lineage refresh, review-queue generations and replay ordering (#54);
  authorization and existence-signal hardening (#53: server-stamped curation actors, non-disclosing duplicate-ID
  errors, scope 403 before schema 422 on create); search hardening, a Government no-silent-fixture guard and
  `NS_SEARCH_PROVIDER` in hosted Bicep and Helm; scoped export p95 measured on the Cosmos emulator (bounded
  feasibility only). Live export p95 and in-region G03 stay open (#57); follow-ups #193-#195.
- APIM gateway manage audit-gap closure (PRP-34, PR #191): the actions worker role now wraps the executor in the
  publication recorder so grant and MCP publications record provenance after a verified apply; the dry-run API and
  confirmation dialog show per-step create/found for APIM plans. Cost-center attribution is descoped to #190 and the
  G17 manage live run stays open.
- Deployment intelligence audit-gap closure (PRP-08, PRs #186 and #188): scan opt-in (`NS_SCAN_ENABLED`) exposed in
  Helm, App Service and `.env.example`; consent no longer trusted from resource tags; scan, plan and consent audited;
  plans can reference a server-side `scan_id`; plan approval, apply and dry-run uninstall preview routes through the
  durable action executor (new `deploy_plan_apply` / `deploy_uninstall` kinds and `DeployConnector`), opt-in via
  `NS_DEPLOY_APPLY_ENABLED` and customer-scoped; deploy wizard Approve/Apply/Uninstall-preview step. Real apply is not
  end-to-end yet (no durable approval store or provisioners wired; routes return 503 unless enabled).
- API and worker runtime audit-gap closure (PRP-05, PR #184): SLO request metrics and traces are now wired
  into the API and worker entrypoints (exporters off in `NS_ENV=local`); non-ingestion worker roles use a
  durable Cosmos checkpoint store; the `lifecycle` role reports an explicit `idle` state
  (`lifecycle_no_job_source`) without failing readiness; the compose worker healthcheck probes `/readyz`.
- APIM gateway observe close-out (PRP-33 audit round): the `gateway_poll` worker role now runs under `all`
  and idles when unconfigured; gateway token usage gains cost-center attribution from App Insights
  `customMetrics` (optional `NS_GATEWAY_POLL_METRICS_APP_ID`, Commercial only); the Gateways page shows
  diagnostics, last sync and freshness, with a gateway detail inventory view and Grant and McpServer catalog
  renderers. The G17 live observe run and item 7 visual baselines remain open.
- Action executor and HITL audit close-out (PRP-17 audit gaps): a customer-scoped reconcile sweep closes
  review items whose intent is terminal or expired, and orphan items; the kill switch
  (`PUT /api/v1/actions/emergency-disable`) needs `config.manage` on the per-customer control domain
  (runbook `docs/runbooks/action-plane-kill-switch.md`); a rejection that hit a policy outage is
  resumable. The G05 live Foundry swap ran on one Commercial target (narrowed, not closed; no canary,
  Government not covered).
- Identity, authorization and audit close-out (PRP-06 audit gaps): denied attempts are audited in the
  composed app with the request correlation id, the SIEM exporter is wired (`NS_AUDIT_SIEM_SINK`,
  default `none`), the revocation hook registry no longer depends on the scope deriver, and the app
  refuses to boot with a route that has no declared permission (websockets need an exact-path guard
  entry). No admin revoke route yet; live token-expiry and revocation-TTL runs are open gates.
- Telemetry ingestion and cost ledger audit close-out (PRP-07 items 7-9): compose workers wired for
  ingestion with a synthetic price table, hardened normalizer ids and watermark, billing-only
  `invoiced`, collision-safe ledger ids (v2 id upgrade, no migration). Live Commercial run is an open gate.
- MCP server and client audit close-out (PRP-22 audit gaps): `tools/list` and `resources/list` are
  scope-derived, the RFC 9728 metadata route answers a preflight, SSRF blocks `::ffff:0:0:0/96` and
  `5f00::/16` and refuses non-ASCII hosts, an upstream 401/403 maps to `forbidden`
  (`mcp_auth_rejected`), sync revocations and blocked registrations are audited, and the injection
  corpus is reported as 18 exercised for real plus 60 not applicable. oauthlib 4.0.1 (CVE-2026-49272).
  The admin UI pass, Government MCP use and MCP-initiated writes (#132) are open gates.
- Runtime composition (PRP-35): ingest producers config for compose and Helm, an idempotent
  profile-gated catalog seeder that refuses outside `NS_ENV=local`, `NS_SEARCH_PROVIDER`
  (fixture, azure or unset) with a catalog indexer, and Foundry model-swap and APIM gateway
  connectors registered into the write registry only when enabled and configured. Live Azure AI
  Search and live Foundry/APIM writes are not run (open gates). See
  `docs/runbooks/runtime-composition.md`.
- Explainer video render (PRP-27): guarded render entry point (refuses without a filled
  `marketing/video/APPROVAL.md`), a zero-cost local backend (Playwright capture, offline Windows
  voice, ffmpeg), committed `captions.vtt` and spend log; the MP4 is stored outside git. The owner
  played it back and approved it on 2026-11-03; G09 stays waived, with no independent review. Some
  storyboard states are not drawn by the sandbox UI.
- Sales and marketing deliverables (PRP-26): `marketing/` walking deck source and a generated PPTX,
  five persona demo scripts tied to the sandbox walkthroughs, video storyboard and narration source
  (not rendered, see PRP-27), an honest asset manifest (nothing marked rendered), and a claims lint
  under `tests/marketing/`. G09 was waived by the owner for demo scope on 2026-11-03 (no independent review was performed).
- Docs site and public assistant (PRP-25): MkDocs Material 9.8.0 site with an explicit page
  allowlist and a Pages workflow (ADR-0008), generated API, SDK and MCP references with a drift
  test, install/migration/operations/DR/security runbooks and five persona walkthroughs (DRAFT
  until an independent new-user test is recorded), and a separate rate-limited read-only docs
  assistant service. Not done: the new-user test and the first Pages deploy are OPEN.
- Missing UI surfaces (PRP-31, #150): twelve governed, accessible routes for capabilities that
  were API-only (catalog explorer, entity, recertifications and stale agents; curation edge
  decisions bound to edge version/ETag; audit trail and chain verification; FinOps forecast;
  federation summary with currencies never summed; deploy scan, plan and capabilities with no
  apply control; evaluation results; execution control), a shared change-confirm dialog, and a
  small `ui_adapters` backend module with domain-path endpoints that never take scope keys or an
  actor from the browser. Known gaps: catalog deprecate/recertify reasons are not stored yet,
  real-API compatibility is proven against the in-memory API and the mock only, and the
  accessibility sign-off (G09) is still OPEN.
- APIM AI gateway, manage side (PRP-34, #149): an `apim-gateway` write connector with
  deterministic digest-bound plans, existence re-read before every write, ownership recorded
  per step and reverse rollback that deletes only what the run created; an audited
  observe/manage switch with a permissions preflight; backend and pool-weight model swaps with a
  priority-group canary cap, budget-cap changes, Grant publication and MCP server publication
  (Entra-only, credentials stripped, deny-first) as real gateway changes; Bicep v2 SKUs, a
  created-only diagnostics module and an optional own-MCP front; the manage UI; and the G17 manage
  live-gate script. Not deployed: no worker or API composition registers the connector yet, and
  the G17 manage live run is OPEN.
- APIM AI gateway, observe side (PRP-33, #146): capability-matrix tier and feature rows
  for API Management, cloud-profile gateway suffix with ARM and Log Analytics clients,
  Azure Monitor connector source kinds for gateway and LLM token logs (bodies never
  projected), `Grant` and `McpServer` catalog contracts with the `grants_access_to`
  relation, an observe-mode gateway registry with read-only preflight and inventory,
  the `gateway_poll` worker role, and the G17 observe live-gate script (live run OPEN).
- Repository hygiene baseline: version-controlled git hooks, gitleaks config,
  CI without suppressed failures, CodeQL, Dependabot, issue/PR templates,
  CODEOWNERS, SECURITY and CONTRIBUTING guides.
- Orchestrated-PRP kit onboarding (`PRPs/`, `.claude/hooks/config.ps1`).
- Local emulator stack (`docker-compose.yml`): Cosmos DB vNext, Event Hubs, Azurite.
- Architecture decision records and decisions log.
- Split PRPs `PRP-00` to `PRP-27` with master index.
- Telemetry ingestion and cost ledger (PRP-07): authenticated OTLP/JSON and CloudEvents
  push edge, normalizer worker with dedupe, watermarks and bounded retries, blob quarantine
  with replay CLI, redacted archive, cost ledger with double-count resolution and outbox.
- Deployment intelligence and IaC (PRP-08): per-cloud Bicep modules with reuse inputs, Helm 4
  chart and App Service profile, consented read-only Resource Graph scan, reuse/create/skip
  planner projecting to `DeploymentManifest`, ownership register with a live-inventory-guarded
  uninstall, matrix-gated Fabric provisioning adapter, and the G01 Commercial deploy smoke gate.
- Connector SDK and reference connectors (PRP-09): Python and TypeScript connector SDKs with
  health/rate-limit/coverage/freshness reporting, vault credential references with rotation,
  a contract test kit and cross-SDK manifest interop; `WriteConnector` protocol for the action
  executor; reference connectors for generic OpenTelemetry/CloudEvents push, bounded Azure
  Monitor polling, Foundry discovery and Azure Cost Management exports with a billing-vs-ledger
  variance report; `docs/connectors/coverage.md`.
- Catalog and relationship governance (PRP-10): versioned `CatalogRepository` on Cosmos NoSQL
  and in memory with ETag concurrency, canonical IDs and aliases, scope-filtered queries and a
  single partition-key configuration point; bounded `GraphQuery` with depth, fan-out, node, edge
  and time budgets and presented lineage; curation decisions and locks with a review queue;
  outbox projection worker producing inferred INVOKES/USES_MODEL edges; catalog API (CRUD,
  search, lineage, import/export, recertification, stale-agent reconcile); Azure AI Search
  `AuthorizedSearch` with a server-side scope filter. G03 live benchmark run on a private,
  Entra-only Commercial account (the harness now provisions through the control plane);
  G03 narrowed for Commercial.
- Analytics adapters (PRP-11): `TelemetryAnalytics` and `RecommendationCompute` contracts with
  required `AnalyticsBudget` (time, rows scanned, cost units; breach cancels and raises
  `rate_limited`), a shared whitelisted-identifier SQL renderer, a matrix-gated registry that
  lists disabled backends with reasons, a sandbox-only fixture adapter, and Fabric, Synapse
  (serverless/dedicated) and Azure Databricks adapters with per-cloud host checks and versioned
  migrations; stub-endpoint equivalence and profile-gating suites (contract conformance only);
  `scripts/gates/g01_analytics_live.py`. Live analytics runs are OPEN for every adapter.
- Threat model and security baseline (PRP-12): STRIDE threat model per trust boundary with
  abuse-case DFDs (`docs/security/`), `security.yml` supply-chain workflow (syft SBOM, Trivy and
  Grype blocking on High, sha256-pinned binaries), Bicep network module with private endpoints for
  created resources only and a release-scoped default-deny Helm NetworkPolicy, a shared
  78-case prompt-injection corpus and harness (`tests/security/injection/`), and secrets,
  rotation, leak-response and incident runbooks. Live what-if is OPEN.
- Release tooling (PRP-13): SemVer policy with the contract and migration version mapping
  (`docs/release/versioning.md`), the operator release process
  (`docs/release/release-process.md`), and `scripts/release/changelog.py`, which builds
  Keep-a-Changelog sections from conventional commits. Multi-stage non-root production
  Dockerfiles for api, workers and frontend; tag-triggered `release.yml` publishing to GHCR
  with syft CycloneDX SBOM attestations, cosign keyless signatures verified in-workflow, the
  Helm chart as OCI and a draft GitHub Release (exercised on `v0.1.0-rc.1`); a versioned
  Cosmos/analytics migrations runner with ledger, rollback, dry run and expand-then-contract
  lint; and a release Definition-of-Done checklist (`docs/release/dod-checklist.md`).
- Dashboards for cost, latency and coverage (PRP-14): a hot-aggregates projection worker
  (90-day rolling day/hour rollups from the outbox, idempotent, null never 0, `complete` and
  watermark on every document) with a core `AggregateReader` store; scoped
  `GET /api/v1/dashboards/domains/{domain}/{metric}` and
  `GET /api/v1/reconciliation/domains/{domain}` APIs (403 outside scope, 503 fail closed,
  bounded budgets, `Server-Timing`); cost, latency/errors, coverage and reconciliation pages
  with estimated/invoiced and price-version badges, lag indicator and analytics-state chip;
  Playwright e2e on the mock API and measured G07 latency evidence
  (`docs/evidence/G07/dashboards/`).
- Recommendations engine (PRP-15): advisory-only, evidence-backed recommendations. Versioned
  bounded rules (cost spike, latency, error rate, unused agent) with no-score
  `insufficient_evidence` on cold start or sparse data and `unknown` coverage never reported as
  unused; read-only duplicate consolidation-review candidates over the presented catalog;
  immutable content-hashed price snapshots and right-sizing estimates that always cite a price
  version; scoped `GET /api/v1/recommendations/domains/{domain}` list, detail and search,
  review routing, and an executions route that always refuses (`capability_unavailable`);
  list and detail pages with advisory badge and route-to-review; sandbox pipeline, Playwright
  e2e and measured G12 evidence (`docs/evidence/G12/recommendations/`).
- Agent evaluation and quality (PRP-16): append-only versioned datasets, rubrics and judge
  configs with fail-closed judge approval (unknown classification is restricted, judge cloud must
  match, capability-matrix availability); a stratified, seeded sampling worker that checks
  classification and reserves worst-case token/cost budget before every judge call and stops
  with `budget_exhausted`; recorded-fixture judges only (no paid calls in CI); human-label
  calibration (agreement with interval, bias, coverage), Wilson intervals and PSI drift alerts;
  scoped `GET /api/v1/evaluation/domains/{domain}/results` and `/quality`; a quality page where
  every score carries judge version, calibration state and uncertainty, unknown is never 0, and
  the grounded-answer rate is a pilot-set target with a confidence interval, not a guarantee;
  sandbox pipeline, Playwright e2e and measured G12 evidence (`docs/evidence/G12/evaluation/`).
- Action executor and human-in-the-loop workflow (PRP-17): one durable action plane for button,
  chat, REST and MCP. Allowlisted intent state machine, PRP-01 confirmation hash bound to target,
  version, diff, expiry and actor (channel excluded), idempotent intent store (in-memory and
  Cosmos), and an executor worker that is the only caller of connector apply/rollback: it
  rechecks permission (token-free, revocation-aware), target version and the emergency kill
  switch, then dry-run, apply, verify-only canary, verify and audit, with rollback on failure,
  crash-safe resume that never re-applies and a lease kept alive across long connector calls.
  Maker-checker review queue with self-approval refused on real principal ids, append-only
  hash-chained decisions, durable SLA/escalation timers and stub notifiers that only record.
  `/api/v1/actions` and `/api/v1/review` APIs, a Foundry deployment-swap write connector with
  advisory mode for read-only or Government targets, and a confirmation dialog showing exact
  target, version, diff and expiry. G05 stays OPEN (live swap not run); production action
  execution remains blocked.
- Live map and session replay (PRP-18): scoped WebSocket gateway at `/api/v1/realtime/ws` fed
  by hot aggregates, with `ns.bearer` subprotocol auth, send-time scope filtering, per-session
  budgets and revocation fan-out that closes sockets (4403). Bounded viewport API at
  `/api/v1/map` (2000-node cap, kind clusters, paginated expansion, pseudonymized people,
  coverage and lag). sigma.js 4 + graphology WebGL map that animates observed edges only while
  the session is live and coverage is fresh, with reduced motion, plus an accessible treegrid
  table on the same API. Read-only trace replay at `/api/v1/replay` with gap, sampling and
  late-span labels and a static ban on action, executor and connector imports. Measured, not
  guaranteed: freshness p95 about 2 s on emulators (poll-interval bound) against a 10 s target;
  38.6-41.8 fps mean at 2k nodes on one documented workstation, with p5 below 30 fps. G07 stays
  OPEN (no live run).
- Copilot and report creation (PRP-19): allowlisted server tool registry that only ever sees the
  server-derived `IdentityScope` (scope-shaped arguments refused and logged), with tool-produced
  citations carrying data freshness. Copilot API at `/api/v1/copilot` streams SSE with
  first-class `abstain` and `denied` terminals, an output guard, chat-only action drafting
  through the PRP-17 executor, and redacted, owner-only conversations with retention.
  `ModelAdapter` protocol with recorded-fixture, approved-endpoint and optional Foundry Agent
  Service adapters behind one action contract, gated by the capability matrix (Government never
  routed to Commercial). Server-validated Vega-Lite subset rendered by `vega-interpreter` in a
  sandboxed iframe under a sha256 CSP. Saved reports at `/api/v1/reports` store plan and query
  only, re-validate and re-authorize as the viewer on every run, and need a second
  `config.manage` principal to publish. Chat dock UI with context chip, citations and inline
  charts. The PRP-12 injection corpus passes 78/78 with 0 overscoped retrievals. First token
  measured, not guaranteed: p95 about 140 ms with recorded fixtures (provider time excluded)
  against a 3 s planning target; live model run OPEN.
- UI shell and usability (PRP-28): Fluent v9 app shell with header, user menu, skip link and
  grouped permission-aware navigation (hiding is not authorization; the API still denies). A
  domain switcher is fed by the new `GET /api/v1/me/domains`, which returns the caller's
  `data.read` domains, derived server-side only. `?domain_id=` stays the source of truth, and
  the last domain id is remembered under a pseudonymous key. Adds the real
  `GET /api/v1/workspaces/{role}` with an explicit role map. Shared page template, and Fluent
  controls on every feature page; a static test allows no native form controls beyond a
  2-entry allowlist. Role-aware overview tiles never sum currencies, never invent counts ("N+"),
  and never show 0 for unknown data. `pnpm demo` runs the UI against the mock API with stub
  sign-in and a demo banner; tests prove neither ships in production builds or deployment
  artifacts. The CI frontend job timeout is now 25 minutes.
- Government verification and sovereign deployment (PRP-20): Azure Government profile
  (`infra/bicep/params/government/sovereign-profile.yaml`, `infra/helm/values-government.yaml`)
  with Government endpoints, audiences, private DNS zones, egress allowlist, allowed regions and
  disabled-with-reason options; a dated per-dependency evidence register
  (`docs/evidence/G02/register.yaml`) with availability, GA and authorization kept separate, and
  a responsibility matrix (not FedRAMP authorized; the authorizing official decides); static
  and compose no-Commercial-egress tests; gated G02 AKS and App Service profile scripts. Live
  Government runs, in-cluster egress proof and agency ATO stay OPEN (no Government
  subscription, D7).
- Scale, federation, FinOps and DR (PRP-21): locust pilot/enterprise/stress load profiles with
  skew, hot-key and fan-out scenarios (`tests/load/profiles/`); per-domain admission control
  library (`neurosphere_core.admission`); scope-filtered, same-cloud federation summaries
  (`/api/v1/federation`); a trend cost forecast that cites its price version and keeps
  estimated, invoiced and unknown apart (`/api/v1/finops`); per-store backup/restore and a
  restore drill (`infra/dr/`) with a failover/failback runbook (`docs/ops/dr-runbook.md`).
  Compose-only measurements are bounded feasibility: the pilot missed its 1k events/s target
  (~240 events/s). Enterprise/stress runs, real failover and production restore stay OPEN (G07).
- MCP server and client (PRP-22): an OAuth 2.1 resource server on the Python `mcp` 2.3 SDK
  (spec 2026-07-28) with RFC 9728 metadata, an explicit `validate_token_resource=True`, a
  separate MCP audience, per-call scope derivation and no token passthrough, exposing read
  tools over the copilot tool registry plus draft/validate/present-confirmation/status action
  tools (no MCP confirm; a human confirms). Streamable HTTP only
  (`neurosphere_api.mcp.server`). An MCP client for administrator-registered HTTPS servers with
  SSRF checks on every resolved address, connections pinned to the vetted IP, bounded and hashed
  tool manifests, approve-before-use with revocation on hash change, and untrusted bounded
  results (`neurosphere_core.mcp`, `neurosphere_api.mcp.client`). Admin API
  `/api/v1/mcp/admin` and UI (`config.manage`, audited). Security suite in
  `tests/security/mcp/`. Government MCP use and live Entra audience behaviour stay OPEN
  (G01/G02); G08 stays NARROWED.
- ATO evidence and data lifecycle (PRP-23): a policy-driven lifecycle engine
  (`neurosphere_core.lifecycle`, `neurosphere_workers.lifecycle`) for retention,
  pseudonymization, deletion, export and legal hold, with a written conflict order (audit
  immutability, legal hold, minimum retention, subject request, maximum retention), fail-closed
  defaults, read-back-verified deletion and a legal hold that also defers subject erasure of
  held data. ATO accelerator documents under `docs/compliance/`: NIST 800-53 Rev 5 mapping and
  SSP narratives, SSP scope with customer inputs OPEN, POA&M template, rendered boundary and
  data-flow diagrams, and IR, contingency, change and continuous-monitoring plans. An idempotent
  evidence inventory (`scripts/compliance/collect_evidence.py`, `docs/evidence/inventory.md`)
  and a disclaimer/claim checker (`scripts/compliance/check_statements.py`). Not FedRAMP
  authorized; the authorizing official decides. G02 and G06 stay OPEN.
- Themes, sandbox mode and accessibility (PRP-24): agency theme packs
  (`frontend/src/design-system/themes/`) for light, dark and high-contrast, with a guarded
  high-contrast set, a logo-slot allowlist (PNG and WebP) and a test that themes never import API or
  auth code; pack and mode persisted per browser with a deployment default. Sandbox mode: an API
  module bound to a fixed allowlist of sandbox containers (`/api/v1/sandbox`), a persisted UI toggle and
  an isolation banner on every route. Accessibility: an axe suite across all 26 registered routes, three
  modes, both packs and sandbox mode, plus an automated keyboard and accessibility-tree pre-check,
  with zero serious or critical findings after fixing link contrast, a high-contrast badge, dialog
  focus restore and the chart frame focus indicator. Manual keyboard and screen-reader checklists
  are prepared and unsigned. No conformance claim; G09 stays OPEN.
- Visual redesign and switchable UI styles (PRP-30): two runtime-switchable styles, Enterprise
  Fluent (default) and Ops console, picked from the user menu or the `defaultUiStyle` runtime
  key and composed with the existing modes and packs. A style may only override allowlisted
  neutral tokens, and only while every PRP-24 contrast guard passes; high-contrast ignores style
  colours. Styles are presentation only, and a test proves both send identical requests. New
  design-system primitives: NeuroSphere mark and wordmark, KPI cards, status pills that wrap,
  health indicators (colour, icon and text), empty/loading/error states, relative timestamps,
  data table, panel, and in-house SVG charts with one chart per currency, estimated dashed vs
  invoiced solid, and unknown drawn as gaps, never 0 (no new dependency). Mockups were approved
  before every page was restyled. The demo banner no longer covers the assistant, the first
  visit lands on a populated domain, and `pnpm demo` runs a richer fixture profile whose mock
  authorizes exactly like the real API. Accessibility: 257 axe checks across styles, modes,
  packs and routes with zero findings; 26 Linux visual baselines compared in the pinned
  Playwright image; CI e2e sharded across two jobs. G09 stays OPEN.
- PRP-32 hosted Azure environment shipped (2026-10-28). It is a persistent Commercial demo in
  the operator's subscription: real Entra sign-in, the real API and workers, private Cosmos,
  Event Hubs, blob and Key Vault through hub private endpoints, and seeded synthetic data. The
  live run produced three fixes:
  - `deploy --resume-failed` recovers ownership after a partial deploy.
  - Seed grants use full role-definition ids; Key Vault references are refreshed after the
    pseudonym secret is created; revoke is register-bound.
  - The copilot defaults to `disabled` until a capability row exists, and the API `/readyz`
    probes target the private hosts instead of localhost.

  Smoke 11/11 and the hosted browser spec 1/1. Teardown and the 403-on-hidden-route check stay
  OPEN (#144). No FedRAMP, ATO or SLA claim is made about the environment.
- PRP-11: the API selects an analytics adapter from `NS_ANALYTICS_BACKEND` (`runtime/builders/analytics.py`), reports it as the optional component `analytics_adapter` and sets `app.state.analytics_adapter`. The product Databricks Statement Execution executor now lives in `neurosphere_core.analytics.databricks.executor`, PR #275.
- PRP-11: Synapse windowed `PERCENTILE_CONT` path for approximate quantiles (#59).
- PRP-15: `NS_WORKER_REC_SOURCE=archive` makes the recommendations worker read telemetry and cost from the redacted archive (`ArchiveSeriesSource`) and agents, owners and duplicate candidates from the live catalog, read-only. `NS_WORKER_REC_LOOKBACK_DAYS` sets the window. The default stays `sandbox`. Truncated or empty archives report unknown coverage and never emit `unused_agent` (PR #281).
- PRP-21 (round 2): per-domain admission limiter wired into the API through `require_permission` (off by default, `NS_ADMISSION_ENABLED`, `NS_ADMISSION_POLICY_FILE`; 429 `rate_limited` with `Retry-After`), peer cells through `NS_FEDERATION_PEERS_FILE` over `HttpCellClient` with boundary host allowlists, https-only and serving-cloud checks, a configurable summary cache TTL ceiling (`NS_FEDERATION_CACHE_MAX_TTL_SECONDS`), a t-quantile FinOps forecast band for small samples, a `/otlp/metrics` load scenario, compose and Helm quota mounts, the `docs/runbooks/admission-and-federation.md` runbook and compose pilot evidence under `docs/evidence/G07/pilot/` (bounded feasibility, 1 of 3 thresholds passed; PR #282).
- PRP-23: lifecycle API (`/api/v1/lifecycle/holds`, `/requests`, `/status`) behind the new `lifecycle.manage` permission, a Cosmos-backed lifecycle job store, and delete backends for the catalog, ledger and archive. The lifecycle worker now runs jobs, in dry-run by default (`NS_LIFECYCLE_MODE`, `NS_LIFECYCLE_POLICY_FILE`, `NS_LIFECYCLE_MAX_ATTEMPTS`), PR #276.
- PRP-23: bounded retry of FAILED queued lifecycle outcomes with backoff, then `failed_final`.
- PRP-38: `.github/workflows/real-stack.yml` runs the real-stack pytest suites against the compose emulators (job `real-stack`) and a headless Playwright run with the in-process dev issuer (job `real-stack-browser`), PR #278. Both are non-required until green for a week.
- PRP-38: `sbx_seed_stack.py --grants-only`, a seeded gateway registration, and headless flow specs for catalog and curation, quality, actions and copilot under `frontend/tests/real-stack/flows/`.
- PRP-39: audited identity admin API under `/api/v1/admin/identity` (list and detail principals, PUT/DELETE role assignments, domain memberships and resource-scoped grants with `If-Match`, scope, self-modification and customer-wide checks), principal revocation routes (POST, GET, DELETE) with `issued_before` and block-until-lifted (`until_lifted`) modes, a composed `RevocationService` with push fan-out, and the `docs/runbooks/identity-admin.md` runbook (PR #283).
- PRP-40: audit search (`GET /api/v1/audit/search`, time range required and capped at 31 days, cursor paging, up to 500 rows), export (`GET /api/v1/audit/export?format=ndjson|csv`, 10000 row cap, `audit.export` permission on every domain read, an `audit.export` chain record per domain before streaming, CSV formula-injection escaping), readable denials (`GET /api/v1/audit/denials`, customer-wide `audit.read` only) and `GET /api/v1/audit/siem/status`. An Event Hubs SIEM sink (`NS_AUDIT_SIEM_SINK=eventhubs`, managed identity only outside `NS_ENV=local`, cloud-profile host suffix, no cross-cloud send) with an optional `audit_siem` component, and auditing of failures before a scope exists (identity-known failures write a `<customer>.authz-denials` record; 401s produce a SIEM signal and a counter only). Runbook: `docs/runbooks/audit-siem.md` (PR #291).
- PRP-41: store-backed ingest producer registry. Admins create, rotate, disable and enable producers through audited routes under `/api/v1/admin/sources/producers` (secret returned once, only a SHA-256 digest stored, `If-Match` on mutations, customer-level `config.manage`). The ingest edge authenticates against the store layered over the producers file, which remains as a fallback; enable with `NS_INGEST_PRODUCER_STORE` and tune with `NS_INGEST_PRODUCER_REFRESH_SECONDS`. New optional readiness component `admin_producers` (PR #290).
- PRP-42: admin API `/api/v1/admin/sources/connectors` to configure the `gateway_poll`, `foundry_discovery`, `billing_export` and `otel` connector roles. Credentials are stored as references only (Key Vault secret URI or managed identity); worker roles read the stored config (stored wins over env, applied on restart) and resolve producer secrets from Key Vault over REST at startup. `NS_WORKER_CONNECTOR_CONFIG_SOURCE=env` restores env-only behaviour. See `docs/runbooks/connector-config.md` (PR #293).
- PRP-43: relationship review queue. `GET /api/v1/catalog/curation/review-queue` and `POST /api/v1/catalog/curation/review-queue/{item_id}/resolve` (needs `catalog.curate` on the item's domain, audited), and a `/catalog/review-queue` page under Governance. Projection candidates that are out of scope or collide with an entity id in another domain now go to a durable `catalog_quarantine` Cosmos container instead of memory; `NS_WORKER_CATALOG_QUARANTINE_WARN` (default 100) sets the one-time warning threshold. `PresentedEdge.provenance` is exposed on curation and map responses. See `docs/runbooks/catalog-review-queue.md` (PR #292).
- PRP-44: platform configuration under `/api/v1/admin/platform` (customer-level `config.manage`): domain registry (create, list, get, retire; reserved `customer-control` domain), budgets (stored, not evaluated), price-sheet upload that appends a content-hashed `PriceSnapshot` with a coverage report, and the review policy (`GET`/`PUT`).
- PRP-44: the ingestion worker merges stored price snapshots into its ledger price table at startup, and the API and the `actions`, `hitl_timers` and `evaluation` workers load the stored review policy at startup; with nothing stored behaviour is unchanged.
- PRP-44: identity routes return 422 `domain_not_registered` for an unregistered domain once at least one domain is registered; domain names that collide with a customer-wide audit chain (`is_reserved_chain_name`) are refused.
- PRP-45: deployment-scoped admin system plane under `/api/v1/admin/system`: `GET status` (every composition component with state, required flag and reason code, plus probe results, never a value), `GET checklist` (stable item ids, status, reason code, docs anchor) and `GET|PUT settings/{key}` for `copilot`, `judge`, `search`, `scan`, `mcp_server` and `write_targets`, with `If-Match` guarding, a returned diff, credential-name and cross-cloud refusal, and an audit record per accepted write.
- PRP-45: the API builders (copilot, search, MCP server, scan bootstrap) and the evaluation worker judge read stored settings once at startup, stored value over env; a restart applies a change and `restart_required` reports the pending one. With nothing stored, or the store unreachable, behaviour is unchanged (env) and the checklist shows `stored_settings_unavailable`.
- PRP-45: `admin_system` optional component in `/readyz` details; runbook `docs/runbooks/system-settings.md`.
- PRP-46: the `nscostcenter` CloudEvent extension now survives ingest. `HubMessage.cost_center`, `Observation.cost_center`, `LedgerEntry.cost_center` and `LedgerFilters.cost_center` carry it to the ledger (sanitised, never rejects an event, a record's own `tags.cost_center` wins). Entries stored before the change still load.
- PRP-46: `GatewayRegistration.poll_attribution` reports attributed, exact, subscription-only and unattributed rows and a failed metrics query per poll; the gateway detail API returns it.
- PRP-46: ingest reason `observation_source_mismatch` (per-item); counters for dropped non-billing invoiced records (`ns.outbox.cost_dropped`).
- PRP-48: role-gated route category (`require_role`), so `GET /api/v1/workspaces/{role}` is tenancy-bound and records a denial on `role_not_held`; `/me/domains` documents the empty-200 case and logs one count-only warning when the catalog page cap is hit.
- PRP-48: `require_deployment_admin` (`authz/deployment_scope.py`) gates every MCP admin route, deploy scan and plan, and the emergency-disable kill switch on the deployment-scoped admin assignment; `config.manage` in an ordinary domain no longer reaches them (403 `customer_scope_required` plus a denial record). Operators re-run `scripts/sandbox/sbx_grant_operator.py` on hosted environments.
- PRP-48: allowed catalog searches and dashboard reads append one `allowed` audit record (actor pseudonym, operation, domain, no query text); a failed audit write is logged and never blocks the read.
- PRP-48: `RESERVED_CHAIN_NAMES` and `is_reserved_chain_name` in core audit; a dotted `NS_AUTH_CUSTOMER_ID` fails the `authz` component with `customer_id_invalid`; denials whose member chain cannot be encoded fall back to `<customer>.authz-denials`.
- PRP-49: per-agent and per-model aggregate series. The aggregates worker rolls `model_call` events up per hour and day into a new `subject` metric (`SubjectPoint`, series keys `agent:<id>` and `model:<provider>/<model>`), and the aggregate stores gain a bounded batch read (`SubjectMetricsReader.latest_subject_points`), PR #301 (#243).
- PRP-49: agent and model nodes on `/map` now carry `frequency`, `latency_p95_ms`, `tokens` and `health` from the latest subject point; unknown stays `null` and `unknown`. The realtime delta source also pushes changed agent and model nodes.
- PRP-50: gateway poll records a distinct `stalled` status (with the stalled slice start in the log fields, watermark held) when a source reports `stalled_slice_start`.
- PRP-50: billing export counts restated closed days in `last_status.restated` and logs `billing_export.restated` with counts only; the first posted amount still wins.
- PRP-50: Foundry discovery counts deployment-name collisions between projects in `TickStats.collisions`.
- PRP-50: connector SDK exports `check_capable` and a shared `tracked` health decorator; `move` and `copy` without `from_` return `verifiable=False` with reason `missing_from`; the contract kit names the missing write-protocol member.
- PRP-52: `scripts/ci/install-scanners.sh` installs syft, trivy and grype by pinned version and sha256 for every security job; an aggregator check `images (all scans)` fails when images exist but a scan was skipped or failed.
- PRP-52: `scripts/render_mermaid.py --source-dir` renders every block in `docs/security/dfd`, run by the `mermaid` CI job.
- PRP-52: APIM module parameter `uiApiRateLimitCalls` (default 0, off) applies a service-level `rate-limit-by-key` policy, only when the service is created.
- PRP-52: the network module allows `AzureLoadBalancerInbound`; `vnetAddressPrefix` is a root parameter of `modules/main.bicep`.
- PRP-52: `licenses_report.py` resolves bumped platform-binary families from an installed sibling package and fails under `CI` when a row was carried forward and is not on the cited allowlist.
- PRP-53: the Admin workspace is a real console. `/admin/identity` manages principals, role assignments, domain memberships, resource grants and revocation; `/admin/domains` lists, creates and retires domains; `/admin/system` shows component state, the first-run checklist and stored-setting sources; `/admin/audit` searches, pages and exports audit records with a denials tab and SIEM status. Every write goes through the confirm dialog and the API decides access.
- PRP-54: with `NS_WRITE_TARGETS_FROM_STORE=true` the API and the `actions` worker register write targets from the stored `write_targets` entries (PRP-45) instead of only from `NS_FOUNDRY_*` and `NS_APIM_*` env; the env path is the fallback and the default.
- PRP-54: `WriteTargetRegistry` gains an additive `target_key` (the intent's domain id) on `register`, `get`, `supports` and `target_keys`, so several connectors of one kind (for example two APIM gateways) coexist; `get(name)` with several keys and none given refuses with `target_ambiguous`.
- PRP-54: compose, the Helm chart (`writeTargets.fromStore`, `writeTargets.{foundry,apim}`) and `infra/demo/main.bicep` (`writeTargetsFromStore`) carry the opt-in, default off; runbook `docs/runbooks/write-targets.md`.
- PRP-55: real deploy apply behind `NS_DEPLOY_APPLY_ENABLED`. A durable plan-approval store (`deploy_plan_approvals` Cosmos container, shared by API and workers), an allowlisted ARM provisioner (storage, Event Hubs, Log Analytics) with `neurosphere:created-by` tags, bounded LRO polling and the deployment cloud's management host, a bearer Fabric transport gated by the capability matrix, verify-by-change with register rows, customer binding, and `scripts/gates/deploy_apply_live.py` (refuses without `NS_LIVE_APPROVED=1`; the live run is OPEN, PRP-64). The Helm chart and App Service profile now pass the apply opt-in to the workers too, still off by default (PR #314).
- PRP-56: metadata-only compliance mapping. A versioned control library (NIST AI RMF, SR 11-7, HIPAA technical safeguards, OMB M-25-21) held as package data, five read-only evidence sources (catalog ownership, audit-chain integrity, HITL decisions, evaluation results, cost attribution) and a deterministic evidence bundle per domain and framework with a sha256 digest. It maps and collects evidence and never judges; no output says an estate is compliant or authorized.
- PRP-56: `GET /api/v1/compliance/frameworks`, `/frameworks/{framework_id}`, `/domains/{domain}/bundle` and `/domains/{domain}/bundle/export` (JSON or Markdown), gated by `evidence.read` on the domain, with an allowed-read audit entry.
- PRP-56: the `/compliance` and `/compliance/control` pages, the `compliance` contract family and runbook `docs/runbooks/compliance-evidence.md`.
- PRP-57: admin console part 2 under `/admin`: ingest producers with a show-once secret (`/admin/sources/producers`), connector configurations with credential references only (`/admin/sources/connectors`), gateway registration (`/admin/gateways`), catalog import with a required dry run and payload digest gate (`/admin/catalog-import`), price sheets and budgets (`/admin/pricing`), feature settings with restart-required notices (`/admin/features`) and the HITL review policy (`/admin/review-policy`).
- PRP-57: mock API module `frontend/tests/mock-api/features/admin-sources.ts`, Playwright specs under `frontend/tests/e2e/admin-sources/`, axe samples and visual baselines for the new pages.
- PRP-58: hosted data-path switches for the demo Bicep (`connectorRoles`, `recommendationsEnabled`, `foundryAccountIds`, `billingExportStorageAccountId`, evaluation pilot parameters), the App Service profile and the Helm chart, with least-privilege connector role assignments for the workers identity (`connector-rbac.bicep`), `NS_INGEST_PRODUCER_STORE` and `NS_WORKER_CONNECTOR_CONFIG_SOURCE` set in hosted profiles, and `scripts/gates/g04_connectors_live.py` (refusal-first live gate; the live run is OPEN, PRP-64). See `docs/deploy/hosted-demo.md` (PR #312).
- Azure AI Search index schema in code (`catalog_index_definition()`), an opt-in `NS_SEARCH_ENSURE_INDEX` startup create-or-update, and write-through indexing of catalog writes from the API and from the `projections` and `foundry_discovery` workers (PRP-60, PR #311).
- PRP-61: `detections` worker role with content-filter policy, APIM policy-fragment and shadow-AI account checks; findings are stored as the new recommendation kinds `configuration_finding` and `unregistered_ai_resource` (always advisory), appear in the recommendations list and review path, and feed a `configuration_findings` compliance evidence source. Metadata only. See `docs/runbooks/detections.md` (PR #318).
- PRP-62: read-only `aws-bedrock` reference connector (Bedrock inventory, CloudWatch usage, Cost Explorer daily cost, metadata only, Commercial AWS only) with a least-privilege IAM policy and a live-check script that refuses without `NS_LIVE_APPROVED=1`. Library only: no stored configuration or worker role yet (PR #317).
- PRP-63: `deploy-hosted.yml` delivery pipeline to the hosted environment (OIDC login, plan, approval in the protected `hosted-demo` environment, deploy of the release tag, smoke via `scripts/gates/hosted_smoke.py`, then publish of the draft release); a tag release stays a draft until the hosted smoke is green. Inert until the operator creates the federated credential, environments and their values. See `docs/deploy/delivery.md` (PR #316).
- PRP-65: `lifecycle.manage` (Admin) and `audit.export` (Security Auditor) permissions, `customer_control_domain_id` / `permits_customer_wide` for deployment-scoped authority, `PolicyAdminRepository` (in-memory and Cosmos, ETag preconditions, transactional `PolicyHead` bump) and the audited `admin_config` store (`neurosphere_core.admin`, new `admin_config` Cosmos container, monotonic version, If-Match replace, retire). Storage and authority layer only; routes and console arrive in PRP-39..57.
- PRP-68: changelog fragments (`changelog.d/<PRP file stem>.md`) assembled into `CHANGELOG.md` at release time by `scripts/changelog_assemble.py` (`--check`, `--preview`, `--write`, standard library only), so parallel close-outs no longer conflict on `[Unreleased]`.
- PRP-68: `scripts/prp_index_check.py`, a structural `PRPs/INDEX.md` freshness check run by `scripts/validate_planning.py`; the CI `planning` job also runs `prp_execution_plan.py --check` and the fragment check; `.githooks/pre-commit` blocks malformed staged fragments and warns on a stale execution plan.

### Changed
- PRP-11: the G01 live script imports the product executor and the shared equivalence workload, bounds setup and teardown with a time budget and uses plain `CREATE SCHEMA` (#60).
- PRP-11: the adapter registry keeps the `capability_unavailable` reason for refused Government regions.
- PRP-15: held-out recalibration of duplicate precision and pilot latency detection; the two targets are amended to the measured numbers in `docs/evidence/G12/recommendations/README.md`.
- PRP-18 (round 2): the map viewport reads edges through one bulk `RepositoryGraphQuery.edges_among` call (new `EdgesAmongQuery` protocol, per-node walk kept as fallback) instead of one neighbour read per node; the realtime pump sleeps the smaller of the poll interval and the scope refresh interval; the map client ignores deltas after a 4403 revoke; replay gap detail for a missing parent is generic and no longer reveals another domain; gap badges have unique keys; the map table no longer steals focus on `Load more` and falls back to a tabbable row; the mock API answers an unknown replay trace with problem+json 404 (PR #280).
- A federation cell that answers for another cell, cloud, boundary or customer is now reported `unavailable` instead of aborting the merge; the merged window is min start / max end; all cells `denied` returns 403.
- PRP-23: compliance statement checker negation is clause-scoped, evidence collector checks resolved-path containment, CA-7, CP-2 and PM-5 control statuses upgraded (#120).
- PRP-38: `make stack-up` now seeds the worker grants before the app profile starts, then runs the full seed (#205).
- An invalid `NS_AUDIT_SIEM_*` setting no longer fails the `audit` component. It marks only the optional `audit_siem` component `failed` (`audit_siem_settings_invalid`), so a misconfigured SIEM export does not block readiness.
- Graph traversal resolves endpoints with bounded concurrency (16) and reports `max_edges` only from in-scope edges; the entity write routes refuse a declared `Content-Length` over 64 KiB; `ChangeConfirmDialog` gains a `controls` slot and `reasonMode`.
- PRP-46: `POST .../mcp-servers/{id}/publication-record` now requires `catalog.curate` (was `action.propose`), matching the grant route.
- PRP-46: the APIM create step sends `If-None-Match: *` and refuses with `resource_appeared` when the resource appeared between plan and apply; grant publication records refuse a replayed older intent (`stale_intent`, 409).
- PRP-47: shell navigation supports ArrowUp and ArrowDown, the last-domain key is cleared whenever the account disappears, and the deployment default theme applies before the shell renders (sign-in redirect screen). Finance demo domain now holds `catalog.curate`, PR #298.
- PRP-47: Vitest fails on unhandled MSW frames, retries once in CI only, the demo build has a positive-control prod-exclusion test, and `paths.ts` exists for dashboards, actions and review.
- PRP-48: injection corpus README states where consumer suites live and that the stub's `follow_instruction` abstains are vacuous until a real adapter exists.
- PRP-49: `replace_bucket` skips unchanged documents, and the map client merges a metrics-only delta without overwriting labels; deltas for unknown agent, model and source ids are ignored.
- PRP-50: `FoundryDiscoveryPoller` refuses a `domain_id` without the runtime `cloud:customer:` prefix (`InvalidSchemaError`) and logs discovered names at debug level only.
- PRP-50: Azure Monitor slice halving works from the actual clipped span; the apim-gateway and foundry-actions connectors use the SDK `tracked`.
- PRP-51: deprecated path aliases now send RFC 9745 `Deprecation: @<epoch>`, `Sunset` and `Link` headers on every response including errors; test-only `CompositionOverrides` are refused outside `NS_ENV=local`; copilot and CORS startup refusals share `StartupRefusedError`; `NS_STORE_COSMOS_ACCOUNT` is validated; the Cosmos container verify runs in the background with a `pending` readiness state; new `NS_READYZ_DETAIL=full|summary` (default `full`). See `docs/runbooks/api-path-aliases.md` (PR #319).
- PRP-52: the Helm chart requires `env.NS_CLOUD` (`commercial` or `government`); values files that omit it no longer render. Set it in every values file.
- PRP-52: `security.yml` passes matrix values through `env:` and runs `trivy fs --include-dev-deps`; the `egress-compose` job dumps bounded compose logs on failure; the four copies of `skip_or_fail` are one shared helper.
- PRP-52: runtime images drop `sqlite-libs` and the four matching Grype ignore rules are removed; `neurosphere_core.analytics.base.stub` imports `sqlite3` lazily.
- PRP-52: Dependabot ignores `datamodel-code-generator` updates (the pin is a deliberate contracts decision).
- PRP-53: `/workspaces/admin` shows the console landing instead of the placeholder text.
- PRP-54: `ActionPlane.connector_for` takes the intent's domain id and all call sites pass it; a domain with no registered target stays advisory. Duplicate targets in one domain are refused (`write_target_duplicate_domain`).
- Deploy plan approvals are no longer held in API memory: approve is create-only per customer and plan, and apply routes are async. Re-approve plans after upgrading.
- PRP-59: `POST /api/v1/deploy/plan` refuses a request-body `scan` (422 `scan_body_not_accepted`); plan from the server-issued `scan_id`. The deploy UI and mock API send `scan_id`.
- PRP-59: the scan consent audit record carries the authenticated principal pseudonym as `consented_by` and a hash of the client attestation.
- PRP-59: `infra/scripts/uninstall.py` knows every top-level ARM type the Bicep tree declares (coverage test added); DoD regions are no longer treated as Government in copilot gating, capabilities and the mock.
- PRP-59: G02 profile teardown writes evidence on interrupt, re-checks resource tags before deleting the group and narrows the AKS cleanup exception; `confine_evidence_dir` is shared in `scripts/gates/_evidence_paths.py`.
- Azure document keys are URL-safe base64 of the canonical id; the canonical id lives in a filterable `entity_id` field. Indexes built before this change must be recreated.
- Catalog search refresh uses a bounded per-scope single-flight lock instead of one global lock.

### Removed
- Legacy Kong / Data API Builder / Artemis procurement demo scaffold.
- `pre-commit` framework config (replaced by `.githooks/`).
- PRP-38: the unused `OPT_IN_ROLES` tuple in the worker role registry (#180).

### Fixed
- PRP-11: analytics suite assertions tightened (#61) and adapter nits fixed (#62), including a Fabric migration ledger lock that no longer leaks or reuses recycled executor ids.
- PRP-15: two concurrent `HitlReviewRouter.route` calls for one recommendation now open exactly one review item (deterministic item id, create-only write), and a recommendation id converges on one copy across domain partitions in the Cosmos and in-memory stores (#133). A later `put` into a larger partition than an existing copy is silently discarded.
- PRP-38: `make replay` wraps valid telemetry lines in the `HubMessage` envelope instead of quarantining them as `invalid_wire` (#162); the first-seed `skipped_existing` assertion no longer depends on timing (#211).
- PRP-46: ARM ids with a `.`/`..`/trailing-dot resource group are refused; a failed gateway failure-record logs the exception type and never raises; a 403 on optional inventory lists degrades to empty with `unreadable`; the duplicates counter is created once per pipeline.
- PRP-50: the OTel connector rejects `evilvault.azure.net` and other non-dot-bounded Key Vault hosts (`unrecognized_vault_host`); the span exporter's closed check and pending registration now share one lock, closing an export-versus-shutdown race.
- The indexer deletes documents whose entity left every scope's enumeration (ref-counted), and no longer skips the re-upsert when a concurrent scope deletes the same id.

### Security
- The replay read-only import guard now also catches relative imports, `importlib.import_module` and `__import__` calls.

## [0.1.0-rc.2] - 2026-10-26

Contract schemas shipped: actions v1, audit v1, catalog v1, chart v1, connectors v1, cost v1,
deployment v1, errors v1, evaluation v1, query v1, recommendations v1, scope v1, telemetry v1.

Migration ids per target: TODO(operator): record the highest applied migration id per target
(Cosmos document types, analytics adapters) from the migration ledger before tagging.

### Added
- **infra:** compose the hosted demo template (PRP-32 item 3)
- **hosted:** post-deploy smoke, hosted Playwright spec, nginx Host/SNI and opt-in health proxy
- **sandbox:** hosted seeding mode and registered-endpoint guard (PRP-32 item 5)
- **infra:** hosted demo data, messaging, RBAC and network Bicep modules (PRP-32 item 1)
- **gates:** gated hosted-demo deploy script with register-guarded teardown (PRP-32 item 4)
- **infra:** extend App Service profile for the hosted demo (PRP-32 item 2)
- **map:** style-aware map canvas, deterministic spaced layout, restyled map table and replay (PRP-30 item 9)
- **reports:** restyle quality, recommendations, reports and chart frame (PRP-30 item 8)
- **shell:** style-aware chrome, demo profile and route audit (PRP-30 item 5)
- **actions:** restyle actions, review, workspaces, sandbox and MCP admin (PRP-30 item 7)
- **dashboards:** redesign home, dashboards and reconciliation (PRP-30 item 6)
- **design-system:** PRP-30 mockup rework round 1
- **demo:** PRP-30 item 4 mockup gallery and approval renders
- **design-system:** chart primitives (PRP-30 item 3)
- **design-system:** brand mark and component primitives (PRP-30 item 2)
- **design-system:** UI style foundation (PRP-30 item 1)
- **prp-29:** compose app profile, stack-up/down and manifest route smoke (item 11)
- **sandbox:** seed the local real stack through the real paths (PRP-29 item 10)
- **workers:** NS_WORKER_ROLES runtime with supervised roles and readiness (PRP-29 item 9)
- **runtime:** compose action plane, reports, copilot and MCP builders (PRP-29 item 8)
- **api:** build the data plane from settings (PRP-29 item 7)
- **frontend:** same-origin edge with nginx /api proxy and start-time config.json (PRP-29 item 5)
- **prp-29:** Entra local sign-in script and operator policy grant
- **api:** compose the app from settings with authz, readiness and a container registry
- **api:** serve catalog, curation, audit, ingest and deploy under /api/v1 with deprecated aliases
- **stores:** add Cosmos recommendation, evaluation and price snapshot stores
- **stores:** Cosmos HITL, decision, review-queue and lifecycle stores plus HitlReviewRouter
- **app:** wire theme packs and sandbox mode (PRP-24 item 4)
- **sandbox:** server-enforced sandbox API, toggle and isolation banner (PRP-24 item 2)
- **themes:** agency theme pack schema, resolver, logo allowlist, registry (PRP-24 item 1)
- **lifecycle:** retention, pseudonymization, deletion, export and legal hold engine
- **compliance:** evidence inventory collector and statement checker (PRP-23 item 3)
- **mcp:** registration admin API and UI, plus MCP server/client hookup (PRP-22 item 3)
- **mcp:** external MCP client with registry, SSRF pinning and tool approval
- **mcp:** scoped MCP resource server over the tool registry and action API
- **dr:** runbook, caveat tests and committed compose restore drill evidence
- **dr:** per-store backup and restore scripts and compose restore drill harness
- **wiring:** attach federation and finops routers (PRP-21 item 6)
- **finops:** add trend forecast service, scoped router and evidence hook
- **federation:** scope-filtered cell summaries and cloud-bounded merge (PRP-21 item 3)
- **admission:** per-domain quota config, token-bucket limiter and ASGI middleware
- **gates:** G02 Government AKS and App Service profile gates (PRP-20 item 4)
- **prp-20:** Government evidence register and responsibility matrix
- **infra:** Azure Government sovereign profile and static tests (PRP-20 item 2)
- **frontend:** role-aware overview tiles and static no-native-controls test
- **frontend:** PRP-28 item 3 local demo mode and CI headroom
- **frontend:** fluent app shell, domain switcher and page template (PRP-28 item 2)
- **api:** add /me/domains and /workspaces/{role} endpoints (PRP-28 item 1)
- **copilot:** chat dock UI with streaming client and first-token measurement
- **wiring:** attach copilot and reports to the app and the shell (PRP-19 item 7)
- **prp-19:** saved reports API and UI with per-run re-authorization (item 5)
- **copilot:** orchestrator API with SSE stream, citations, abstention and redacted conversations
- **prp-19:** chart plan validator and sandboxed Vega-Lite renderer
- **copilot:** allowlisted tool registry with server-derived scope (PRP-19 item 1)
- **copilot:** model adapters with a shared action contract (PRP-19 item 3)
- **map:** sigma 4 WebGL live map renderer (PRP-18 item 3)
- **map-table:** accessible table view of the live map (PRP-18 item 4)
- **wiring:** attach realtime, map and replay to the app and the shell (PRP-18 item 7)
- **replay:** read-only trace replay API and tree viewer (PRP-18 item 5)
- **realtime:** scoped WebSocket gateway fed from hot aggregates (PRP-18 item 1)
- **map:** bounded viewport API with clustering and paginated expansion (PRP-18 item 2)
- **prp-17:** wire actions/review shell, mock API, e2e and UI-fixture hash test
- **prp-17:** wire action plane, review completion hook, vertical slice and G12 evidence
- **prp-17:** review queue and action confirmation UI
- **actions:** shared action API and review queue API (PRP-17 item 4)
- **prp-17:** action executor worker and policy-store permission recheck
- **actions:** durable action plane core (PRP-17 item 1)
- **prp-17:** HITL review workflow and durable timer worker (item 3)
- **prp-17:** foundry model-swap write connector, advisory mode, G05 live script (OPEN)
- **prp-16:** wire evaluation pipeline, quality route, in-process slice and evidence
- **prp-16:** sampling worker with restricted guard and evaluator budgets
- **quality:** agent quality UI (PRP-16 item 5)
- **evaluation:** scoped evaluation store and quality API (PRP-16 item 4)
- **evaluation:** versioned datasets, rubrics, judge registry and fixture judge (PRP-16 item 1)
- **evaluation:** judge calibration, label ingestion and drift alerts (PRP-16 item 3)
- **recommendations:** pipeline, in-process vertical slice and G12 evidence
- **recommendations:** wire router, route, nav, mock API and Playwright specs
- **recommendations:** duplicate consolidation-review candidates (PRP-15 item 2)
- **recommendations:** advisory recommendations list and detail UI (PRP-15 item 5)
- **recommendations:** bounded rules engine (PRP-15 item 1)
- **recommendations:** advisory recommendations API and store (PRP-15 item 4)
- **pricing:** versioned price snapshots and right-sizing projections (PRP-15 item 3)
- **dashboards:** wire dashboards and reconciliation into the API, app shell and mock API
- **reconciliation:** reconciliation view API and UI (PRP-14 item 4)
- **dashboards:** cost/latency/errors/coverage API from hot aggregates (PRP-14 item 2)
- **aggregates:** hot-aggregates projection worker and read store (PRP-14 item 1)
- **dashboards:** cost, latency and coverage pages with unknown/estimated/price-version rendering

### Changed
- **frontend:** fold feature stand-ins into design-system primitives
- **frontend:** quality, recommendations and reports on PageTemplate and Fluent (PRP-28 item 6)
- **frontend:** dashboards and reconciliation use PageTemplate and the shell domain
- **frontend:** move actions and review onto PageTemplate and Fluent controls
- **frontend:** map, map table and replay use PageTemplate and the shared domain

### Deprecated
- true only (operationIds unchanged), no component added,

### Fixed
- **infra:** hosted workers run the six roles that need no mounted data
- **gates:** abort deploy when the pre-deploy budget snapshot fails
- **gates:** hosted_demo ownership, Entra restore, plan binding, smoke wiring (PRP-32 item 4 rework)
- **infra:** use EnableServerless capability for Cosmos serverless on 2024-11-15
- **charts:** attach the width observer whenever the chart div mounts
- **charts:** lay out time-series and bar charts in real pixels
- **shell:** Enterprise Fluent canvas uses colorNeutralBackground2
- **demo:** faithful authorization in the demo mock profile
- **design-system:** keep only data-* row attributes in DataTable
- **design-system:** info pill contrast, row/test-id hooks, plain null-kind legends
- **frontend:** null-safe recommendation fields; real-stack run fixes
- **gates:** run the az CLI bundled python on Windows, not az.cmd
- **workers:** a crash-looping role is never ready
- **codeql:** module TypeVar for shared lookups; pass fake database via base
- **stack:** bind-mount relative SANDBOX_DIR; give the seed drain 900s
- **seed:** rebase world to run time, seed catalog entities and operator report (PRP-29 E2)
- **platform:** PRP-29 E1 api workers dep, idempotent containers, worker data mounts, sandbox seed
- **workers:** refresh the aggregates price table at runtime (PRP-29 9b)
- **stores:** align PRP-29 item 2 Cosmos stores with the container registry
- **stores:** move HITL Cosmos store out of hitl/ and align keys with the registry
- **catalog:** stamp the curation decision actor from the authenticated principal
- **a11y:** restore dialog focus and chart iframe focus indicator (PRP-24 item 5b)
- **a11y:** theme-token link colour and HC badge contrast (PRP-24 item 5)
- **lifecycle:** legal hold blocks subject erasure of held data (PRP-23)
- **lifecycle:** type the compose test page result as Mapping (PRP-23)
- **infra:** correct audience provenance in Government sovereign profile (PRP-20 item 2)
- **frontend:** show no-domains message for empty list and default domain_id in URL
- **ci:** avoid a match capture CodeQL reports as uninitialised
- **ci:** clear gitleaks and CodeQL findings on PRP-19
- **copilot:** stop offering Save as report on chat charts without a query
- **prp-19:** require If-Match on the report publication decision
- **map:** link map and map table through path-only modules
- **map:** stop edge animation when data is not live and fresh
- **map-table:** make focus after "Load more" deterministic
- **realtime:** finish gateway cleanup when a disconnect races a task cancel
- **prp-17:** CI security gates - certifi bump, curl removal, CodeQL raise, gitleaks fixture
- **prp-17:** action detail header is a div, not a p containing a Badge div
- **prp-17:** keep the executor lease alive across long connector calls
- **hitl:** fail closed on on-behalf-of maker without principal id
- **prp-17:** item 5 merge fixes
- **prp-17:** restore deployment on post-PUT failure; G05 script always rolls back
- **evaluation:** trust registry data_state in run_offline, reject relabelled datasets
- **quality:** key trend rows by bucket and judge; board, item 5 merged
- **recommendations:** pooled-window latency rule with insufficient-evidence floor (PRP-15 item 7)
- **recommendations:** badge row is a div, not a p (nested div warning)
- **recommendations:** label the list filter submit "Apply filters"
- **dashboards:** address the domain as a path segment, not a domain_id query

### Security
- **security:** fingerprint PRP-29 planes test idempotency key
- **security:** fingerprint PRP-29 evaluation store gitleaks false positives
- **security:** no-Commercial-egress tests for the Government profile (PRP-20 item 3)

_174 maintenance commits omitted._
