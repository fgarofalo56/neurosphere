# API reference

> Generated file. Do not edit; run `uv run python docs/reference/generate.py`.
> Source commit: `28057b21af861d6098f89cbfc49a13dc9cab9a9a`. Generated: 2026-12-28.
> Sources: `services/api/openapi.json`, `packages/contracts/schemas/errors/v1/error-codes.json`.

NeuroSphere API version 0.1.0, OpenAPI 3.1.0. 370 operations on 316 paths.

## Status and verification

This page documents the committed API contract. It is not evidence that a live deployment, provider or region behaves as described. Operations whose summary or description says preview or unverified carry a **Preview/unverified** marker, and operations the contract marks deprecated carry **Deprecated**. Capability rows that are unverified in the capability matrix stay unverified here. Availability, feature maturity and authorization are separate gates; nothing here claims an authorization or compliance status.

## Error taxonomy

Errors are RFC 9457 problem details (`ProblemDetails`, `application/problem+json`) with one of the codes below. The table is the committed taxonomy; a `reason` is mandatory where noted.

| Code | HTTP | Retryable | Reason | Retry-After | Meaning |
|---|---|---|---|---|---|
| `unauthorized` | 401 | no | optional | forbidden | No valid authenticated identity (missing, expired or wrong-audience credential). Re-authenticate; never retried automatically. |
| `forbidden` | 403 | no | optional | forbidden | Authenticated, but the server-derived IdentityScope does not permit the query, tool, export, push or action. Fail closed; no privileged bypass. |
| `capability_unavailable` | 409 | no | required | forbidden | The request is schema-valid but conflicts with the deployment's current capability state (cloud, region, SKU, GA or authorization scope per the capability matrix). 409 rather than 422 so that 422 always means 'fix the payload'. A machine-readable reason is mandatory so the UI can show the option disabled with its reason. Never satisfied by routing Government data to Commercial. |
| `stale_version` | 409 | no | optional | forbidden | Target version or ETag no longer matches (optimistic concurrency). The caller must re-read and re-confirm; an action is never blindly retried against a changed target. |
| `rate_limited` | 429 | yes | optional | required | A rate limit or bounded budget was exceeded. Retry after retry_after_seconds. |
| `invalid_schema` | 422 | no | optional | forbidden | The request body failed contract validation. The optional errors array carries JSON Pointers to the offending members. |
| `dependency_transient` | 503 | yes | optional | optional | A downstream dependency failed transiently. 503 by default (including fail-closed policy-store outage); 502 when an upstream returned an invalid response. Retry with backoff. |
| `not_found` | 404 | no | optional | forbidden | No route matches, or the named resource does not exist in the caller's scope. Added in 1.1.0 (PRP-37). A resource outside the caller's IdentityScope is reported as not_found or forbidden per route policy, never with details of the other tenant or domain. |
| `method_not_allowed` | 405 | no | optional | forbidden | The route exists but does not accept this HTTP method. Added in 1.1.0 (PRP-37). |
| `payload_too_large` | 413 | no | optional | forbidden | The request body exceeds the route's size limit. Shrink the payload; never retried automatically. Added in 1.1.0 (PRP-37). |
| `internal_error` | 500 | no | optional | forbidden | An unexpected server fault. The body carries only the correlation_id; no stack trace, exception text, query or secret. Not retried automatically. Added in 1.1.0 (PRP-37). |

Framework-level validation failures on some routes surface as the OpenAPI `HTTPValidationError` (HTTP 422) shape listed per operation below.

## Endpoint index

| Tag | Method | Path | Summary |
|---|---|---|---|
| actions | GET | `/api/v1/actions/domains/{domain}/intents` | List Intents |
| actions | POST | `/api/v1/actions/domains/{domain}/intents` | Draft Intent |
| actions | GET | `/api/v1/actions/domains/{domain}/intents/{intent_id}` | Get Intent |
| actions | POST | `/api/v1/actions/domains/{domain}/intents/{intent_id}/confirm` | Confirm Intent |
| actions | POST | `/api/v1/actions/domains/{domain}/intents/{intent_id}/confirmation` | Present Confirmation |
| actions | POST | `/api/v1/actions/domains/{domain}/intents/{intent_id}/decisions` | Decide Intent |
| actions | POST | `/api/v1/actions/domains/{domain}/intents/{intent_id}/validate` | Validate Intent |
| actions | GET | `/api/v1/actions/emergency-disable` | Read Emergency Disable |
| actions | PUT | `/api/v1/actions/emergency-disable` | Set Emergency Disable |
| admin-capture | GET | `/api/v1/admin/interactions/capture-policies` | List Capture Policies |
| admin-capture | GET | `/api/v1/admin/interactions/capture-policies/{policy_id}` | Get Capture Policy |
| admin-capture | GET | `/api/v1/admin/interactions/capture-status` | Capture Status |
| admin-connectors | GET | `/api/v1/admin/sources/connectors` | List Connectors |
| admin-connectors | POST | `/api/v1/admin/sources/connectors` | Create Connector |
| admin-connectors | GET | `/api/v1/admin/sources/connectors/{config_id}` | Get Connector |
| admin-connectors | PUT | `/api/v1/admin/sources/connectors/{config_id}` | Replace Connector |
| admin-connectors | DELETE | `/api/v1/admin/sources/connectors/{config_id}` | Retire Connector |
| admin-connectors | POST | `/api/v1/admin/sources/connectors/{config_id}/disable` | Disable Connector |
| admin-connectors | POST | `/api/v1/admin/sources/connectors/{config_id}/enable` | Enable Connector |
| admin-connectors | GET | `/api/v1/admin/sources/connectors/{config_id}/worker-access` | Get Worker Access |
| admin-connectors | POST | `/api/v1/admin/sources/connectors/{config_id}/worker-access` | Grant Worker Access |
| admin-connectors | DELETE | `/api/v1/admin/sources/connectors/{config_id}/worker-access` | Revoke Worker Access |
| admin-coverage | GET | `/api/v1/admin/sources/coverage` | Estate Coverage |
| admin-identity | GET | `/api/v1/admin/identity/claim-mapped-principals` | List Claim Mapped Principals |
| admin-identity | GET | `/api/v1/admin/identity/principals` | List Principals |
| admin-identity | GET | `/api/v1/admin/identity/principals/{principal_id}` | Get Principal |
| admin-identity | PUT | `/api/v1/admin/identity/principals/{principal_id}/domain-memberships/{domain_id}` | Put Domain Membership |
| admin-identity | DELETE | `/api/v1/admin/identity/principals/{principal_id}/domain-memberships/{domain_id}` | Delete Domain Membership |
| admin-identity | PUT | `/api/v1/admin/identity/principals/{principal_id}/grants/{grant_id}` | Put Grant |
| admin-identity | DELETE | `/api/v1/admin/identity/principals/{principal_id}/grants/{grant_id}` | Delete Grant |
| admin-identity | GET | `/api/v1/admin/identity/principals/{principal_id}/revocation` | Get Revocation |
| admin-identity | POST | `/api/v1/admin/identity/principals/{principal_id}/revocation` | Revoke Principal |
| admin-identity | DELETE | `/api/v1/admin/identity/principals/{principal_id}/revocation` | Lift Revocation |
| admin-identity | PUT | `/api/v1/admin/identity/principals/{principal_id}/role-assignments/{assignment_id}` | Put Role Assignment |
| admin-identity | DELETE | `/api/v1/admin/identity/principals/{principal_id}/role-assignments/{assignment_id}` | Delete Role Assignment |
| admin-identity | GET | `/api/v1/admin/identity/role-mapping` | Get Role Mapping |
| admin-notifications | GET | `/api/v1/admin/notifications/channel-kinds` | Channel Kinds |
| admin-notifications | GET | `/api/v1/admin/notifications/channels` | List Channels |
| admin-notifications | POST | `/api/v1/admin/notifications/channels` | Create Channel |
| admin-notifications | GET | `/api/v1/admin/notifications/channels/{channel_id}` | Get Channel |
| admin-notifications | PUT | `/api/v1/admin/notifications/channels/{channel_id}` | Replace Channel |
| admin-notifications | DELETE | `/api/v1/admin/notifications/channels/{channel_id}` | Delete Channel |
| admin-notifications | POST | `/api/v1/admin/notifications/channels/{channel_id}/test` | Test Channel |
| admin-notifications | GET | `/api/v1/admin/notifications/deliveries` | List Deliveries |
| admin-notifications | GET | `/api/v1/admin/notifications/subscriptions` | List Subscriptions |
| admin-notifications | POST | `/api/v1/admin/notifications/subscriptions` | Create Subscription |
| admin-notifications | GET | `/api/v1/admin/notifications/subscriptions/{subscription_id}` | Get Subscription |
| admin-notifications | PUT | `/api/v1/admin/notifications/subscriptions/{subscription_id}` | Replace Subscription |
| admin-notifications | DELETE | `/api/v1/admin/notifications/subscriptions/{subscription_id}` | Delete Subscription |
| admin-platform-budgets | GET | `/api/v1/admin/platform/budgets` | List Budgets |
| admin-platform-budgets | POST | `/api/v1/admin/platform/budgets` | Create Budget |
| admin-platform-budgets | GET | `/api/v1/admin/platform/budgets/{budget_id}` | Get Budget |
| admin-platform-budgets | PUT | `/api/v1/admin/platform/budgets/{budget_id}` | Replace Budget |
| admin-platform-budgets | DELETE | `/api/v1/admin/platform/budgets/{budget_id}` | Delete Budget |
| admin-platform-domains | GET | `/api/v1/admin/platform/domains` | List Domains |
| admin-platform-domains | POST | `/api/v1/admin/platform/domains` | Create Domain |
| admin-platform-domains | GET | `/api/v1/admin/platform/domains/{domain_id}` | Get Domain |
| admin-platform-domains | POST | `/api/v1/admin/platform/domains/{domain_id}/retire` | Retire Domain |
| admin-platform-price-sheets | GET | `/api/v1/admin/platform/price-sheets` | List Price Sheets |
| admin-platform-price-sheets | POST | `/api/v1/admin/platform/price-sheets` | Upload Price Sheet |
| admin-platform-price-sheets | GET | `/api/v1/admin/platform/price-sheets/{snapshot_id}` | Get Price Sheet |
| admin-platform-price-sheets | GET | `/api/v1/admin/platform/price-sheets/{snapshot_id}/coverage` | Get Price Sheet Coverage |
| admin-platform-residency | GET | `/api/v1/admin/platform/residency` | Residency Report |
| admin-platform-review-policy | GET | `/api/v1/admin/platform/review-policy` | Get Review Policy |
| admin-platform-review-policy | PUT | `/api/v1/admin/platform/review-policy` | Put Review Policy |
| admin-producers | GET | `/api/v1/admin/sources/producers` | List Producers |
| admin-producers | POST | `/api/v1/admin/sources/producers` | Create Producer |
| admin-producers | GET | `/api/v1/admin/sources/producers/{producer_id}` | Get Producer |
| admin-producers | POST | `/api/v1/admin/sources/producers/{producer_id}/disable` | Disable Producer |
| admin-producers | POST | `/api/v1/admin/sources/producers/{producer_id}/enable` | Enable Producer |
| admin-producers | POST | `/api/v1/admin/sources/producers/{producer_id}/rotate` | Rotate Producer |
| admin-quarantine | GET | `/api/v1/admin/quarantine` | List Quarantine |
| admin-quarantine | GET | `/api/v1/admin/quarantine/{doc_id}` | Get Quarantine Record |
| admin-system | GET | `/api/v1/admin/system/checklist` | System Checklist |
| admin-system | GET | `/api/v1/admin/system/status` | System Status |
| admin-system-settings | GET | `/api/v1/admin/system/settings` | List Settings |
| admin-system-settings | GET | `/api/v1/admin/system/settings/{key}` | Get Setting |
| admin-system-settings | PUT | `/api/v1/admin/system/settings/{key}` | Put Setting |
| agent-identity | GET | `/api/v1/agent-identity/domains/{domain}/aliases` | Read Alias |
| agent-identity | PUT | `/api/v1/agent-identity/domains/{domain}/aliases` | Declare Alias |
| alert-rules | GET | `/api/v1/admin/alert-rules` | List Rules |
| alert-rules | POST | `/api/v1/admin/alert-rules` | Create Rule |
| alert-rules | GET | `/api/v1/admin/alert-rules/{alert_rule_id}` | Get Rule |
| alert-rules | PUT | `/api/v1/admin/alert-rules/{alert_rule_id}` | Update Rule |
| alert-rules | POST | `/api/v1/admin/alert-rules/{alert_rule_id}/disable` | Disable Rule |
| attestation | GET | `/api/v1/catalog/attestations/domains/{domain}/campaigns` | List Campaigns |
| attestation | POST | `/api/v1/catalog/attestations/domains/{domain}/campaigns` | Create Campaign |
| attestation | GET | `/api/v1/catalog/attestations/domains/{domain}/campaigns/{campaign_id}` | Get Campaign |
| attestation | POST | `/api/v1/catalog/attestations/domains/{domain}/campaigns/{campaign_id}/activate` | Activate Campaign |
| attestation | POST | `/api/v1/catalog/attestations/domains/{domain}/campaigns/{campaign_id}/close` | Close Campaign |
| attestation | GET | `/api/v1/catalog/attestations/domains/{domain}/campaigns/{campaign_id}/evidence` | Campaign Evidence |
| attestation | GET | `/api/v1/catalog/attestations/domains/{domain}/obligations` | List Obligations |
| attestation | GET | `/api/v1/catalog/attestations/domains/{domain}/obligations/{attestation_id}` | Get Obligation |
| attestation | POST | `/api/v1/catalog/attestations/domains/{domain}/obligations/{attestation_id}/attest` | Attest |
| audit | GET | `/api/v1/audit/chains/{chain_id}/records` | List Audit Records |
| audit | GET | `/api/v1/audit/chains/{chain_id}/verify` | Verify Audit Chain |
| audit | GET | `/api/v1/audit/denials` | List Audit Denials |
| audit | GET | `/api/v1/audit/export` | Export Audit Records |
| audit | GET | `/api/v1/audit/search` | Search Audit Records |
| audit | GET | `/api/v1/audit/siem/status` | Audit Siem Status |
| audit | GET | `/audit/chains/{chain_id}/records` | List Audit Records |
| audit | GET | `/audit/chains/{chain_id}/verify` | Verify Audit Chain |
| cards | GET | `/api/v1/cards/domains/{domain}/agent-versions/{subject_id}` | Agent Card |
| cards | GET | `/api/v1/cards/domains/{domain}/exports/agent-versions/{subject_id}` | Export Agent Card |
| cards | GET | `/api/v1/cards/domains/{domain}/exports/model-deployments/{subject_id}` | Export Model Card |
| cards | GET | `/api/v1/cards/domains/{domain}/model-deployments/{subject_id}` | Model Card |
| catalog | POST | `/api/v1/catalog/access/could` | Who could access these data assets |
| catalog | POST | `/api/v1/catalog/access/dependents` | Entities affected when a node fails |
| catalog | POST | `/api/v1/catalog/access/query` | Who reads or writes these data assets |
| catalog | GET | `/api/v1/catalog/access/region-groups` | Region groups available to the access query |
| catalog | GET | `/api/v1/catalog/completeness` | Registration metadata completeness of active agents |
| catalog | POST | `/api/v1/catalog/edge-assertions` | Assert a declared catalog edge |
| catalog | GET | `/api/v1/catalog/entities` | List Entities |
| catalog | POST | `/api/v1/catalog/entities` | Create Entity |
| catalog | GET | `/api/v1/catalog/entities/{entity_id}` | Get Entity |
| catalog | PUT | `/api/v1/catalog/entities/{entity_id}` | Update Entity |
| catalog | POST | `/api/v1/catalog/entities/{entity_id}/deprecate` | Deprecate Entity |
| catalog | POST | `/api/v1/catalog/entities/{entity_id}/recertify` | Recertify Owner |
| catalog | GET | `/api/v1/catalog/export` | Export |
| catalog | POST | `/api/v1/catalog/grants/{entity_id}/publication` | Record Publication |
| catalog | POST | `/api/v1/catalog/grants/{entity_id}/publish` | Publish Grant |
| catalog | POST | `/api/v1/catalog/grants/{entity_id}/unpublish` | Unpublish Grant |
| catalog | POST | `/api/v1/catalog/identity/domains/{domain}/run-as` | Declare a run-as identity |
| catalog | GET | `/api/v1/catalog/identity/domains/{domain}/subjects/{entity_id}` | Run-as identities and entitlements of a subject |
| catalog | POST | `/api/v1/catalog/import` | Import Entities |
| catalog | GET | `/api/v1/catalog/labels/domains/{domain}/mappings` | Label mappings of a domain |
| catalog | PUT | `/api/v1/catalog/labels/domains/{domain}/mappings/{mapping_id}` | Create or replace a label mapping |
| catalog | GET | `/api/v1/catalog/labels/domains/{domain}/status` | Customer label coverage |
| catalog | GET | `/api/v1/catalog/labels/domains/{domain}/unmapped` | Customer labels no mapping covers |
| catalog | POST | `/api/v1/catalog/lineage-export/domains/{domain}/drafts` | Draft a lineage push |
| catalog | GET | `/api/v1/catalog/lineage-export/domains/{domain}/preview` | Preview a lineage push |
| catalog | POST | `/api/v1/catalog/lineage/impact` | Impact |
| catalog | POST | `/api/v1/catalog/lineage/neighbors` | Neighbors |
| catalog | GET | `/api/v1/catalog/mcp-servers/{entity_id}/publication` | Mcp Publication Status |
| catalog | POST | `/api/v1/catalog/mcp-servers/{entity_id}/publication-record` | Record Mcp Publication |
| catalog | POST | `/api/v1/catalog/mcp-servers/{entity_id}/publish` | Publish Mcp Server |
| catalog | POST | `/api/v1/catalog/mcp-servers/{entity_id}/unpublish` | Unpublish Mcp Server |
| catalog | GET | `/api/v1/catalog/recertifications` | Recertifications |
| catalog | POST | `/api/v1/catalog/reconcile/stale-agents/confirm` | Stale Confirm |
| catalog | POST | `/api/v1/catalog/reconcile/stale-agents/dry-run` | Stale Dry Run |
| catalog | POST | `/api/v1/catalog/search` | Search |
| catalog | GET | `/api/v1/catalog/undeclared-agents` | Telemetry-discovered agents awaiting registration |
| catalog | GET | `/api/v1/catalog/versions` | Revisions of a catalog entity |
| catalog | GET | `/api/v1/catalog/versions/diff` | Diff between two revisions of a catalog entity |
| catalog | POST | `/catalog/access/could` | Who could access these data assets |
| catalog | POST | `/catalog/access/dependents` | Entities affected when a node fails |
| catalog | POST | `/catalog/access/query` | Who reads or writes these data assets |
| catalog | GET | `/catalog/access/region-groups` | Region groups available to the access query |
| catalog | GET | `/catalog/completeness` | Registration metadata completeness of active agents |
| catalog | POST | `/catalog/edge-assertions` | Assert a declared catalog edge |
| catalog | GET | `/catalog/entities` | List Entities |
| catalog | POST | `/catalog/entities` | Create Entity |
| catalog | GET | `/catalog/entities/{entity_id}` | Get Entity |
| catalog | PUT | `/catalog/entities/{entity_id}` | Update Entity |
| catalog | POST | `/catalog/entities/{entity_id}/deprecate` | Deprecate Entity |
| catalog | POST | `/catalog/entities/{entity_id}/recertify` | Recertify Owner |
| catalog | GET | `/catalog/export` | Export |
| catalog | POST | `/catalog/grants/{entity_id}/publication` | Record Publication |
| catalog | POST | `/catalog/grants/{entity_id}/publish` | Publish Grant |
| catalog | POST | `/catalog/grants/{entity_id}/unpublish` | Unpublish Grant |
| catalog | POST | `/catalog/identity/domains/{domain}/run-as` | Declare a run-as identity |
| catalog | GET | `/catalog/identity/domains/{domain}/subjects/{entity_id}` | Run-as identities and entitlements of a subject |
| catalog | POST | `/catalog/import` | Import Entities |
| catalog | GET | `/catalog/labels/domains/{domain}/mappings` | Label mappings of a domain |
| catalog | PUT | `/catalog/labels/domains/{domain}/mappings/{mapping_id}` | Create or replace a label mapping |
| catalog | GET | `/catalog/labels/domains/{domain}/status` | Customer label coverage |
| catalog | GET | `/catalog/labels/domains/{domain}/unmapped` | Customer labels no mapping covers |
| catalog | POST | `/catalog/lineage-export/domains/{domain}/drafts` | Draft a lineage push |
| catalog | GET | `/catalog/lineage-export/domains/{domain}/preview` | Preview a lineage push |
| catalog | POST | `/catalog/lineage/impact` | Impact |
| catalog | POST | `/catalog/lineage/neighbors` | Neighbors |
| catalog | GET | `/catalog/mcp-servers/{entity_id}/publication` | Mcp Publication Status |
| catalog | POST | `/catalog/mcp-servers/{entity_id}/publication-record` | Record Mcp Publication |
| catalog | POST | `/catalog/mcp-servers/{entity_id}/publish` | Publish Mcp Server |
| catalog | POST | `/catalog/mcp-servers/{entity_id}/unpublish` | Unpublish Mcp Server |
| catalog | GET | `/catalog/recertifications` | Recertifications |
| catalog | POST | `/catalog/reconcile/stale-agents/confirm` | Stale Confirm |
| catalog | POST | `/catalog/reconcile/stale-agents/dry-run` | Stale Dry Run |
| catalog | POST | `/catalog/search` | Search |
| catalog | GET | `/catalog/undeclared-agents` | Telemetry-discovered agents awaiting registration |
| catalog | GET | `/catalog/versions` | Revisions of a catalog entity |
| catalog | GET | `/catalog/versions/diff` | Diff between two revisions of a catalog entity |
| catalog-approvals | GET | `/api/v1/catalog/approvals/domains/{domain}/agent-versions/{entity_id}` | Status |
| catalog-approvals | POST | `/api/v1/catalog/approvals/domains/{domain}/agent-versions/{entity_id}/submit` | Submit |
| catalog-approvals | POST | `/api/v1/catalog/approvals/domains/{domain}/agent-versions/{entity_id}/suspend` | Suspend |
| catalog-approvals | GET | `/api/v1/catalog/approvals/domains/{domain}/pending` | Pending |
| catalog-curation | GET | `/api/v1/catalog/curation/edges/{edge_id}` | Presented |
| catalog-curation | POST | `/api/v1/catalog/curation/edges/{edge_id}/decisions` | Decide |
| catalog-curation | GET | `/api/v1/catalog/curation/edges/{edge_id}/observations` | Observations |
| catalog-curation | GET | `/api/v1/catalog/curation/edges/{edge_id}/overrides` | Overrides |
| catalog-curation | GET | `/api/v1/catalog/curation/review-queue` | Review Queue |
| catalog-curation | POST | `/api/v1/catalog/curation/review-queue/{item_id}/resolve` | Resolve Review Item |
| catalog-curation | GET | `/catalog/curation/edges/{edge_id}` | Presented |
| catalog-curation | POST | `/catalog/curation/edges/{edge_id}/decisions` | Decide |
| catalog-curation | GET | `/catalog/curation/edges/{edge_id}/observations` | Observations |
| catalog-curation | GET | `/catalog/curation/edges/{edge_id}/overrides` | Overrides |
| catalog-curation | GET | `/catalog/curation/review-queue` | Review Queue |
| catalog-curation | POST | `/catalog/curation/review-queue/{item_id}/resolve` | Resolve Review Item |
| compliance | GET | `/api/v1/compliance/domains/{domain}/bundle` | Get Bundle |
| compliance | GET | `/api/v1/compliance/domains/{domain}/bundle/export` | Export Bundle |
| compliance | GET | `/api/v1/compliance/frameworks` | List Frameworks |
| compliance | GET | `/api/v1/compliance/frameworks/{framework_id}` | Get Framework |
| copilot | GET | `/api/v1/copilot/conversations` | List Conversations |
| copilot | POST | `/api/v1/copilot/conversations` | Create Conversation |
| copilot | GET | `/api/v1/copilot/conversations/{conversation_id}` | Get Conversation |
| copilot | DELETE | `/api/v1/copilot/conversations/{conversation_id}` | Delete Conversation |
| copilot | POST | `/api/v1/copilot/conversations/{conversation_id}/messages` | Post Message |
| copilot | GET | `/api/v1/copilot/status` | Copilot Status |
| dashboards | GET | `/api/v1/dashboards/domains/{domain}/{metric}` | Get Dashboard |
| deploy | POST | `/api/v1/deploy/apply/domains/{domain}/plans/apply` | Apply Plan |
| deploy | POST | `/api/v1/deploy/apply/domains/{domain}/plans/approve` | Approve Plan |
| deploy | POST | `/api/v1/deploy/apply/domains/{domain}/uninstall/preview` | Preview Uninstall |
| deploy | POST | `/api/v1/deploy/plan` | Plan |
| deploy | POST | `/api/v1/deploy/scan` | Scan |
| deploy | POST | `/v1/deploy/plan` | Plan |
| deploy | POST | `/v1/deploy/scan` | Scan |
| evaluation | GET | `/api/v1/evaluation/domains/{domain}/calibration-samples` | Calibration Sample |
| evaluation | GET | `/api/v1/evaluation/domains/{domain}/quality` | Quality |
| evaluation | GET | `/api/v1/evaluation/domains/{domain}/results` | List Results |
| evaluation | GET | `/api/v1/evaluation/safety/domains/{domain}/subjects/{subject_id}/records` | List Records |
| evaluation | POST | `/api/v1/evaluation/safety/domains/{domain}/subjects/{subject_id}/records` | Record |
| evaluation | POST | `/api/v1/evaluation/safety/domains/{domain}/subjects/{subject_id}/records/from-evaluation/{evaluation_id}` | Record From Evaluation |
| federation | GET | `/api/v1/federation/cell-summary` | Cell Summary |
| federation | GET | `/api/v1/federation/summary` | Merged Summary |
| finops | GET | `/api/v1/finops/domains/{domain}/forecast` | Get Forecast |
| finops-budgets | GET | `/api/v1/finops/budgets` | List Budget Statuses |
| finops-budgets | POST | `/api/v1/finops/budgets/{budget_id}/cutoff-proposal` | Propose Cutoff |
| finops-budgets | GET | `/api/v1/finops/budgets/{budget_id}/status` | Get Budget Status |
| finops-chargeback | GET | `/api/v1/finops/chargeback/domains/{domain}/cost-centers` | Cost Centers |
| finops-chargeback | GET | `/api/v1/finops/chargeback/domains/{domain}/cost-centers/export` | Export Cost Centers |
| gateways | GET | `/api/v1/gateways/domains/{domain}/gateways` | List Gateways |
| gateways | POST | `/api/v1/gateways/domains/{domain}/gateways` | Register Gateway |
| gateways | GET | `/api/v1/gateways/domains/{domain}/gateways/{gateway_id}` | Get Gateway |
| gateways | GET | `/api/v1/gateways/domains/{domain}/gateways/{gateway_id}/inventory` | Get Inventory |
| gateways | POST | `/api/v1/gateways/domains/{domain}/gateways/{gateway_id}/mode` | Change Gateway Mode |
| gateways | POST | `/api/v1/gateways/domains/{domain}/gateways/{gateway_id}/sync` | Sync Gateway |
| governance-checks | POST | `/api/v1/governance/checks/registration` | Registration Check |
| governance-decide | POST | `/api/v1/governance/decide` | Decide |
| governance-decide | GET | `/api/v1/governance/decide/status` | Decide Status |
| governance-enforcement | GET | `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings` | List Enforcement Bindings |
| governance-enforcement | GET | `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings/{binding_id}` | Get Enforcement Binding |
| governance-enforcement | POST | `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings/{binding_id}/apply` | Draft Gateway Apply |
| governance-enforcement | POST | `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings/{binding_id}/check` | Check Gateway Binding |
| governance-enforcement | POST | `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings/{binding_id}/record` | Record Gateway Apply |
| governance-enforcement | POST | `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings/{binding_id}/remove` | Draft Gateway Remove |
| governance-enforcement | GET | `/api/v1/governance/enforcement/tools/domains/{domain}/bindings` | List Tool Guard Bindings |
| governance-enforcement | GET | `/api/v1/governance/enforcement/tools/domains/{domain}/decisions/summary` | Get Tool Guard Decision Summary |
| governance-policy | GET | `/api/v1/governance/policy/domains/{domain}/bindings` | List Bindings |
| governance-policy | GET | `/api/v1/governance/policy/domains/{domain}/exceptions` | List Exceptions |
| governance-policy | GET | `/api/v1/governance/policy/domains/{domain}/policies` | List Policies |
| governance-policy | POST | `/api/v1/governance/policy/domains/{domain}/policies` | Create Policy Draft |
| governance-policy | GET | `/api/v1/governance/policy/domains/{domain}/policies/{policy_id}` | Get Policy |
| governance-policy | PUT | `/api/v1/governance/policy/domains/{domain}/policies/{policy_id}/draft` | Replace Policy Draft |
| governance-policy | POST | `/api/v1/governance/policy/domains/{domain}/policies/{policy_id}/publish` | Draft Policy Publish |
| governance-policy | POST | `/api/v1/governance/policy/domains/{domain}/policies/{policy_id}/retire` | Draft Policy Retire |
| governance-policy | GET | `/api/v1/governance/policy/domains/{domain}/policies/{policy_id}/versions` | List Policy Versions |
| governance-policy | GET | `/api/v1/governance/policy/domains/{domain}/violations` | List Violations |
| governance-policy | GET | `/api/v1/governance/policy/domains/{domain}/violations/{violation_id}` | Get Violation |
| governance-policy | POST | `/api/v1/governance/policy/domains/{domain}/violations/{violation_id}/exception-requests` | Request Policy Exception |
| governance-policy | GET | `/api/v1/governance/policy/status` | Governance Policy Status |
| governance-trail | GET | `/api/v1/governance/trail` | Read Governance Trail |
| health | GET | `/healthz` | Healthz |
| health | GET | `/readyz` | Readyz |
| incidents | GET | `/api/v1/incidents` | List Incidents |
| incidents | GET | `/api/v1/incidents/{incident_id}` | Get Incident |
| incidents | POST | `/api/v1/incidents/{incident_id}/acknowledge` | Acknowledge Incident |
| incidents | POST | `/api/v1/incidents/{incident_id}/assign` | Assign Incident |
| incidents | POST | `/api/v1/incidents/{incident_id}/comment` | Comment Incident |
| incidents | POST | `/api/v1/incidents/{incident_id}/reopen` | Reopen Incident |
| incidents | POST | `/api/v1/incidents/{incident_id}/resolve` | Resolve Incident |
| incidents | GET | `/api/v1/incidents/{incident_id}/tickets` | Ticket systems, the exact ticket a draft would create, and ticket intents |
| incidents | POST | `/api/v1/incidents/{incident_id}/tickets/draft` | Draft a ticket_create intent for an incident |
| incidents | POST | `/api/v1/incidents/{incident_id}/tickets/link` | Record a verified ticket on the incident |
| ingest | POST | `/api/v1/ingest/capture-scope` | Capture Scope |
| ingest | POST | `/api/v1/ingest/events` | Events |
| ingest | POST | `/api/v1/ingest/interactions` | Interactions |
| ingest | POST | `/api/v1/ingest/otlp/metrics` | Metrics |
| ingest | POST | `/api/v1/ingest/otlp/traces` | Traces |
| ingest | POST | `/v1/ingest/capture-scope` | Capture Scope |
| ingest | POST | `/v1/ingest/events` | Events |
| ingest | POST | `/v1/ingest/interactions` | Interactions |
| ingest | POST | `/v1/ingest/otlp/metrics` | Metrics |
| ingest | POST | `/v1/ingest/otlp/traces` | Traces |
| interactions | POST | `/api/v1/domains/{domain_id}/interaction-exports` | Create Interaction Export |
| interactions | GET | `/api/v1/domains/{domain_id}/interaction-exports/{export_id}` | Get Interaction Export |
| interactions | GET | `/api/v1/domains/{domain_id}/interaction-exports/{export_id}/bundle` | Download Interaction Export |
| interactions | GET | `/api/v1/domains/{domain_id}/interactions` | Search Interactions |
| interactions | GET | `/api/v1/domains/{domain_id}/interactions/{interaction_id}` | Get Interaction |
| interactions | POST | `/api/v1/domains/{domain_id}/interactions/{interaction_id}/content-reads` | Read Interaction Content |
| lifecycle | GET | `/api/v1/lifecycle/holds` | List Holds |
| lifecycle | POST | `/api/v1/lifecycle/holds` | Place Hold |
| lifecycle | DELETE | `/api/v1/lifecycle/holds/{hold_id}` | Release Hold |
| lifecycle | GET | `/api/v1/lifecycle/requests` | List Requests |
| lifecycle | POST | `/api/v1/lifecycle/requests` | Submit Request |
| lifecycle | GET | `/api/v1/lifecycle/requests/{request_id}` | Get Request |
| lifecycle | GET | `/api/v1/lifecycle/status` | Status |
| map | POST | `/api/v1/map/domains/{domain_id}/impact` | Post Impact |
| map | GET | `/api/v1/map/domains/{domain_id}/neighborhood/{node_id}` | Get Neighborhood |
| map | GET | `/api/v1/map/domains/{domain_id}/search` | Search |
| map | GET | `/api/v1/map/domains/{domain_id}/viewport` | Get Viewport |
| mcp-admin | GET | `/api/v1/mcp/admin/servers` | List Servers |
| mcp-admin | POST | `/api/v1/mcp/admin/servers` | Register Server |
| mcp-admin | GET | `/api/v1/mcp/admin/servers/{server_id}` | Get Server |
| mcp-admin | PATCH | `/api/v1/mcp/admin/servers/{server_id}` | Update Server |
| mcp-admin | PUT | `/api/v1/mcp/admin/servers/{server_id}/private-network` | Set Private Network |
| mcp-admin | DELETE | `/api/v1/mcp/admin/servers/{server_id}/private-network` | Clear Private Network |
| mcp-admin | POST | `/api/v1/mcp/admin/servers/{server_id}/sync` | Sync Server |
| mcp-admin | GET | `/api/v1/mcp/admin/servers/{server_id}/tools` | List Tools |
| mcp-admin | POST | `/api/v1/mcp/admin/servers/{server_id}/tools/{tool_name}/approval` | Approve Tool |
| mcp-admin | DELETE | `/api/v1/mcp/admin/servers/{server_id}/tools/{tool_name}/approval` | Revoke Tool |
| me | GET | `/api/v1/me/access` | My Access |
| me | GET | `/api/v1/me/domains` | My Domains |
| product-metrics | GET | `/api/v1/metrics/product/customer` | Customer Metrics |
| product-metrics | GET | `/api/v1/metrics/product/domains/{domain}` | Domain Metrics |
| recommendations | GET | `/api/v1/recommendations/domains/{domain}` | List Recommendations |
| recommendations | POST | `/api/v1/recommendations/domains/{domain}/executions` | Refuse Execution |
| recommendations | GET | `/api/v1/recommendations/domains/{domain}/items/{recommendation_id}` | Get Recommendation |
| recommendations | POST | `/api/v1/recommendations/domains/{domain}/match` | Match Agents |
| recommendations | POST | `/api/v1/recommendations/domains/{domain}/match/feedback` | Record Match Feedback |
| recommendations | GET | `/api/v1/recommendations/domains/{domain}/match/metrics` | Match Metrics |
| recommendations | POST | `/api/v1/recommendations/domains/{domain}/review-requests` | Create Review Request |
| reconciliation | GET | `/api/v1/reconciliation/domains/{domain}` | Reconcile |
| replay | GET | `/api/v1/replay/domains/{domain_id}/traces` | List Traces |
| replay | GET | `/api/v1/replay/domains/{domain_id}/traces/{trace_id}` | Get Trace |
| reports | GET | `/api/v1/reports/domains/{domain_id}/reports` | List Reports |
| reports | POST | `/api/v1/reports/domains/{domain_id}/reports` | Create Report |
| reports | GET | `/api/v1/reports/domains/{domain_id}/reports/{report_id}` | Get Report |
| reports | PUT | `/api/v1/reports/domains/{domain_id}/reports/{report_id}` | Update Report |
| reports | DELETE | `/api/v1/reports/domains/{domain_id}/reports/{report_id}` | Delete Report |
| reports | POST | `/api/v1/reports/domains/{domain_id}/reports/{report_id}/publication` | Request Publication |
| reports | POST | `/api/v1/reports/domains/{domain_id}/reports/{report_id}/publication/decision` | Decide Publication |
| reports | POST | `/api/v1/reports/domains/{domain_id}/reports/{report_id}/run` | Run Report |
| reports | POST | `/api/v1/reports/domains/{domain_id}/reports/{report_id}/shares` | Share Report |
| reports | DELETE | `/api/v1/reports/domains/{domain_id}/reports/{report_id}/shares/{principal_id}` | Unshare Report |
| review | GET | `/api/v1/review/domains/{domain}/items` | List Items |
| review | GET | `/api/v1/review/domains/{domain}/items/{item_id}` | Get Item |
| review | POST | `/api/v1/review/domains/{domain}/items/{item_id}/assignment` | Assign Item |
| review | POST | `/api/v1/review/domains/{domain}/items/{item_id}/decisions` | Decide Item |
| risk | GET | `/api/v1/risk/domains/{domain}/systems` | List Systems |
| risk | POST | `/api/v1/risk/domains/{domain}/systems` | Create System |
| risk | GET | `/api/v1/risk/domains/{domain}/systems/{system_id}` | Get System |
| risk | PUT | `/api/v1/risk/domains/{domain}/systems/{system_id}` | Update System |
| risk | GET | `/api/v1/risk/domains/{domain}/systems/{system_id}/assessments` | List Assessments |
| risk | POST | `/api/v1/risk/domains/{domain}/systems/{system_id}/assessments` | Create Assessment |
| risk | GET | `/api/v1/risk/domains/{domain}/systems/{system_id}/assessments/{assessment_id}/versions/{version}` | Get Assessment Version |
| risk | PUT | `/api/v1/risk/domains/{domain}/systems/{system_id}/assessments/{assessment_id}/versions/{version}` | Save Draft |
| risk | POST | `/api/v1/risk/domains/{domain}/systems/{system_id}/assessments/{assessment_id}/versions/{version}/submit` | Submit |
| risk | GET | `/api/v1/risk/domains/{domain}/systems/{system_id}/determinations` | List Determinations |
| risk | POST | `/api/v1/risk/domains/{domain}/systems/{system_id}/determinations` | Record Determination |
| risk | POST | `/api/v1/risk/domains/{domain}/systems/{system_id}/register` | Register System |
| risk | GET | `/api/v1/risk/domains/{domain}/systems/{system_id}/related-controls` | Related Controls |
| risk | POST | `/api/v1/risk/domains/{domain}/systems/{system_id}/retire` | Retire System |
| risk | GET | `/api/v1/risk/questionnaires/{template_id}` | Get Questionnaire |
| sandbox | GET | `/api/v1/sandbox/entities` | Entities |
| sandbox | POST | `/api/v1/sandbox/reset` | Reset |
| sandbox | GET | `/api/v1/sandbox/status` | Status |
| sources-status | GET | `/api/v1/admin/sources/status` | Admin Source Status |
| sources-status | GET | `/api/v1/sources/status` | Source Status |
| ui-adapters | GET | `/api/v1/audit/domains` | Audit Domains |
| ui-adapters | GET | `/api/v1/audit/domains/{domain}/records` | Audit Domain Records |
| ui-adapters | GET | `/api/v1/audit/domains/{domain}/verify` | Audit Domain Verify |
| ui-adapters | GET | `/api/v1/capabilities` | Capabilities |
| ui-adapters | GET | `/api/v1/catalog/domains/{domain}/curation/edges/{edge_id}` | Read Edge In Domain |
| ui-adapters | POST | `/api/v1/catalog/domains/{domain}/curation/edges/{edge_id}/decisions` | Decide In Domain |
| ui-adapters | GET | `/api/v1/catalog/domains/{domain}/entities` | List Domain Entities |
| ui-adapters | POST | `/api/v1/catalog/domains/{domain}/entities` | Create Entity In Domain |
| ui-adapters | PUT | `/api/v1/catalog/domains/{domain}/entities/{entity_id}` | Update Entity In Domain |
| ui-adapters | GET | `/api/v1/catalog/domains/{domain}/export` | Export Domain |
| ui-adapters | POST | `/api/v1/catalog/domains/{domain}/search` | Search Domain |
| workspaces | GET | `/api/v1/workspaces/{role}` | Workspace |

## Endpoints

### Tag: actions

#### GET `/api/v1/actions/domains/{domain}/intents`

- Operation id: `list_intents_api_v1_actions_domains__domain__intents_get`
- Summary: List Intents
- Parameters: `domain` (path, required), `state` (query), `cursor` (query), `limit` (query)
- Responses: `200` `ActionList`; `422` `HTTPValidationError`

#### POST `/api/v1/actions/domains/{domain}/intents`

- Operation id: `draft_intent_api_v1_actions_domains__domain__intents_post`
- Summary: Draft Intent
- Parameters: `domain` (path, required)
- Request body: application/json: `DraftIntentBody` (required)
- Responses: `201` `ActionView`; `422` `HTTPValidationError`

#### GET `/api/v1/actions/domains/{domain}/intents/{intent_id}`

- Operation id: `get_intent_api_v1_actions_domains__domain__intents__intent_id__get`
- Summary: Get Intent
- Parameters: `domain` (path, required), `intent_id` (path, required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### POST `/api/v1/actions/domains/{domain}/intents/{intent_id}/confirm`

- Operation id: `confirm_intent_api_v1_actions_domains__domain__intents__intent_id__confirm_post`
- Summary: Confirm Intent
- Parameters: `domain` (path, required), `intent_id` (path, required)
- Request body: application/json: `ConfirmBody` (required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### POST `/api/v1/actions/domains/{domain}/intents/{intent_id}/confirmation`

- Operation id: `present_confirmation_api_v1_actions_domains__domain__intents__intent_id__confirmation_post`
- Summary: Present Confirmation
- Parameters: `domain` (path, required), `intent_id` (path, required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### POST `/api/v1/actions/domains/{domain}/intents/{intent_id}/decisions`

- Operation id: `decide_intent_api_v1_actions_domains__domain__intents__intent_id__decisions_post`
- Summary: Decide Intent
- Parameters: `domain` (path, required), `intent_id` (path, required)
- Request body: application/json: `neurosphere_api__actions__models__DecisionBody` (required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### POST `/api/v1/actions/domains/{domain}/intents/{intent_id}/validate`

- Operation id: `validate_intent_api_v1_actions_domains__domain__intents__intent_id__validate_post`
- Summary: Validate Intent
- Parameters: `domain` (path, required), `intent_id` (path, required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### GET `/api/v1/actions/emergency-disable`

- Operation id: `read_emergency_disable_api_v1_actions_emergency_disable_get`
- Summary: Read Emergency Disable
- Responses: `200` `EmergencyDisableView`

#### PUT `/api/v1/actions/emergency-disable`

- Operation id: `set_emergency_disable_api_v1_actions_emergency_disable_put`
- Summary: Set Emergency Disable
- Request body: application/json: `EmergencyDisableBody` (required)
- Responses: `200` `EmergencyDisableView`; `422` `HTTPValidationError`

### Tag: admin-capture

#### GET `/api/v1/admin/interactions/capture-policies`

- Operation id: `list_capture_policies_api_v1_admin_interactions_capture_policies_get`
- Summary: List Capture Policies
- Description: Capture policies (metadata only): scope, sources, parts, redaction mode, kept categories, sampling, retention, state, version and the approval audit id. With `domain_id`, `config.manage` in that domain; without it, customer-level `config.manage`. Read-only: changes are `capture_policy_change` actions.
- Parameters: `limit` (query), `domain_id` (query)
- Responses: `200` `CapturePolicyPage`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/interactions/capture-policies/{policy_id}`

- Operation id: `get_capture_policy_api_v1_admin_interactions_capture_policies__policy_id__get`
- Summary: Get Capture Policy
- Description: One capture policy (metadata only). `config.manage` on the policy's domain or customer-level; a policy the caller may not read is 404 like an unknown one.
- Parameters: `policy_id` (path, required)
- Responses: `200` `CapturePolicyView`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/interactions/capture-status`

- Operation id: `capture_status_api_v1_admin_interactions_capture_status_get`
- Summary: Capture Status
- Description: Whether interaction capture is on, the off reason code when it is off, policy counts per state and, for customer-level callers, the deployment-wide counters (captured, skipped, failed by reason, shed). Reason `capture_not_configured` when capture was not composed.
- Parameters: `domain_id` (query)
- Responses: `200` `CaptureStatusView`; `422` `HTTPValidationError`

### Tag: admin-connectors

#### GET `/api/v1/admin/sources/connectors`

- Operation id: `list_connectors_api_v1_admin_sources_connectors_get`
- Summary: List Connectors
- Parameters: `connector_kind` (query), `include_retired` (query), `limit` (query)
- Responses: `200` `ConnectorPage`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/sources/connectors`

- Operation id: `create_connector_api_v1_admin_sources_connectors_post`
- Summary: Create Connector
- Request body: application/json: `ConnectorConfig` (required)
- Responses: `201` `ConnectorView`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/sources/connectors/{config_id}`

- Operation id: `get_connector_api_v1_admin_sources_connectors__config_id__get`
- Summary: Get Connector
- Parameters: `config_id` (path, required)
- Responses: `200` `ConnectorView`; `422` `HTTPValidationError`

#### PUT `/api/v1/admin/sources/connectors/{config_id}`

- Operation id: `replace_connector_api_v1_admin_sources_connectors__config_id__put`
- Summary: Replace Connector
- Parameters: `config_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `ConnectorConfig` (required)
- Responses: `200` `ConnectorView`; `422` `HTTPValidationError`

#### DELETE `/api/v1/admin/sources/connectors/{config_id}`

- Operation id: `retire_connector_api_v1_admin_sources_connectors__config_id__delete`
- Summary: Retire Connector
- Parameters: `config_id` (path, required), `If-Match` (header, required)
- Responses: `200` `ConnectorView`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/sources/connectors/{config_id}/disable`

- Operation id: `disable_connector_api_v1_admin_sources_connectors__config_id__disable_post`
- Summary: Disable Connector
- Parameters: `config_id` (path, required), `If-Match` (header, required)
- Responses: `200` `ConnectorView`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/sources/connectors/{config_id}/enable`

- Operation id: `enable_connector_api_v1_admin_sources_connectors__config_id__enable_post`
- Summary: Enable Connector
- Parameters: `config_id` (path, required), `If-Match` (header, required)
- Responses: `200` `ConnectorView`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/sources/connectors/{config_id}/worker-access`

- Operation id: `get_worker_access_api_v1_admin_sources_connectors__config_id__worker_access_get`
- Summary: Get Worker Access
- Parameters: `config_id` (path, required)
- Responses: `200` `WorkerAccessView`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/sources/connectors/{config_id}/worker-access`

- Operation id: `grant_worker_access_api_v1_admin_sources_connectors__config_id__worker_access_post`
- Summary: Grant Worker Access
- Parameters: `config_id` (path, required)
- Responses: `200` `WorkerAccessView`; `422` `HTTPValidationError`

#### DELETE `/api/v1/admin/sources/connectors/{config_id}/worker-access`

- Operation id: `revoke_worker_access_api_v1_admin_sources_connectors__config_id__worker_access_delete`
- Summary: Revoke Worker Access
- Parameters: `config_id` (path, required)
- Responses: `200` `WorkerAccessView`; `422` `HTTPValidationError`

### Tag: admin-coverage

#### GET `/api/v1/admin/sources/coverage`

- Operation id: `estate_coverage_api_v1_admin_sources_coverage_get`
- Summary: Estate Coverage
- Description: What each installed estate connector covers and how fresh it is. Rows come from the customer's active connector configurations and the installed connectors: a config with a status shows it, one never run is `awaiting_first_run`, a switched-off one is `disabled`, a connector with no config is `not_built` (with its reason) or `not_configured`. A run state whose last run is older than three intervals (at least two hours) is `stale` with reason `connector_runner_not_reporting`. Statuses of retired configurations are not listed. Unknown values are null, never 0. Customer-level `config.manage` only.
- Responses: `200` `CoveragePage`

### Tag: admin-identity

#### GET `/api/v1/admin/identity/claim-mapped-principals`

- Operation id: `list_claim_mapped_principals_api_v1_admin_identity_claim_mapped_principals_get`
- Summary: List Claim Mapped Principals
- Description: People who got a role from the Entra role mapping in the last 30 days, newest first. They have no stored policy document unless an administrator gave them one.
- Responses: `200` `ClaimMappedPrincipals`

#### GET `/api/v1/admin/identity/principals`

- Operation id: `list_principals_api_v1_admin_identity_principals_get`
- Summary: List Principals
- Parameters: `cursor` (query), `limit` (query)
- Responses: `200` `PrincipalPage`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/identity/principals/{principal_id}`

- Operation id: `get_principal_api_v1_admin_identity_principals__principal_id__get`
- Summary: Get Principal
- Parameters: `principal_id` (path, required)
- Responses: `200` `PrincipalAccessSummary`; `422` `HTTPValidationError`

#### PUT `/api/v1/admin/identity/principals/{principal_id}/domain-memberships/{domain_id}`

- Operation id: `put_domain_membership_api_v1_admin_identity_principals__principal_id__domain_memberships__domain_id__put`
- Summary: Put Domain Membership
- Parameters: `principal_id` (path, required), `domain_id` (path, required), `If-Match` (header)
- Request body: application/json: `DomainMembershipChange` (required)
- Responses: `200` `PrincipalAccessSummary`; `422` `HTTPValidationError`

#### DELETE `/api/v1/admin/identity/principals/{principal_id}/domain-memberships/{domain_id}`

- Operation id: `delete_domain_membership_api_v1_admin_identity_principals__principal_id__domain_memberships__domain_id__delete`
- Summary: Delete Domain Membership
- Parameters: `principal_id` (path, required), `domain_id` (path, required), `reason` (query), `If-Match` (header)
- Responses: `200` `PrincipalAccessSummary`; `422` `HTTPValidationError`

#### PUT `/api/v1/admin/identity/principals/{principal_id}/grants/{grant_id}`

- Operation id: `put_grant_api_v1_admin_identity_principals__principal_id__grants__grant_id__put`
- Summary: Put Grant
- Parameters: `principal_id` (path, required), `grant_id` (path, required), `If-Match` (header)
- Request body: application/json: `ResourceGrantChange` (required)
- Responses: `200` `PrincipalAccessSummary`; `422` `HTTPValidationError`

#### DELETE `/api/v1/admin/identity/principals/{principal_id}/grants/{grant_id}`

- Operation id: `delete_grant_api_v1_admin_identity_principals__principal_id__grants__grant_id__delete`
- Summary: Delete Grant
- Parameters: `principal_id` (path, required), `grant_id` (path, required), `If-Match` (header)
- Responses: `200` `PrincipalAccessSummary`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/identity/principals/{principal_id}/revocation`

- Operation id: `get_revocation_api_v1_admin_identity_principals__principal_id__revocation_get`
- Summary: Get Revocation
- Parameters: `principal_id` (path, required)
- Responses: `200` `RevocationStatus`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/identity/principals/{principal_id}/revocation`

- Operation id: `revoke_principal_api_v1_admin_identity_principals__principal_id__revocation_post`
- Summary: Revoke Principal
- Parameters: `principal_id` (path, required)
- Request body: application/json: `RevocationRequest` (required)
- Responses: `200` `RevocationStatus`; `422` `HTTPValidationError`

#### DELETE `/api/v1/admin/identity/principals/{principal_id}/revocation`

- Operation id: `lift_revocation_api_v1_admin_identity_principals__principal_id__revocation_delete`
- Summary: Lift Revocation
- Parameters: `principal_id` (path, required), `reason` (query)
- Responses: `200` `RevocationStatus`; `422` `HTTPValidationError`

#### PUT `/api/v1/admin/identity/principals/{principal_id}/role-assignments/{assignment_id}`

- Operation id: `put_role_assignment_api_v1_admin_identity_principals__principal_id__role_assignments__assignment_id__put`
- Summary: Put Role Assignment
- Parameters: `principal_id` (path, required), `assignment_id` (path, required), `If-Match` (header)
- Request body: application/json: `RoleAssignmentChange` (required)
- Responses: `200` `PrincipalAccessSummary`; `422` `HTTPValidationError`

#### DELETE `/api/v1/admin/identity/principals/{principal_id}/role-assignments/{assignment_id}`

- Operation id: `delete_role_assignment_api_v1_admin_identity_principals__principal_id__role_assignments__assignment_id__delete`
- Summary: Delete Role Assignment
- Parameters: `principal_id` (path, required), `assignment_id` (path, required), `reason` (query), `If-Match` (header)
- Responses: `200` `PrincipalAccessSummary`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/identity/role-mapping`

- Operation id: `get_role_mapping_api_v1_admin_identity_role_mapping_get`
- Summary: Get Role Mapping
- Description: The effective Entra claim to role mapping of this deployment, read only: the bound tenant, audience and cloud, and each entry's id, claim kind (`roles` or `groups`), claim value, role, domain mode (`all` or `explicit`) and customer control flag. `active` is false and `entries` empty when no mapping is configured. The mapping is deployment configuration (`NS_AUTH_ROLE_MAPPINGS`) and cannot be changed through the API. Needs `policy.manage` on the whole deployment (the customer control domain).
- Responses: `200` `RoleMappingView`

### Tag: admin-notifications

#### GET `/api/v1/admin/notifications/channel-kinds`

- Operation id: `channel_kinds_api_v1_admin_notifications_channel_kinds_get`
- Summary: Channel Kinds
- Responses: `200` `KindList`

#### GET `/api/v1/admin/notifications/channels`

- Operation id: `list_channels_api_v1_admin_notifications_channels_get`
- Summary: List Channels
- Responses: `200` `ChannelList`

#### POST `/api/v1/admin/notifications/channels`

- Operation id: `create_channel_api_v1_admin_notifications_channels_post`
- Summary: Create Channel
- Request body: application/json: `object` (required)
- Responses: `201` `ChannelView`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/notifications/channels/{channel_id}`

- Operation id: `get_channel_api_v1_admin_notifications_channels__channel_id__get`
- Summary: Get Channel
- Parameters: `channel_id` (path, required)
- Responses: `200` `ChannelView`; `422` `HTTPValidationError`

#### PUT `/api/v1/admin/notifications/channels/{channel_id}`

- Operation id: `replace_channel_api_v1_admin_notifications_channels__channel_id__put`
- Summary: Replace Channel
- Parameters: `channel_id` (path, required), `If-Match` (header)
- Request body: application/json: `object` (required)
- Responses: `200` `ChannelView`; `422` `HTTPValidationError`

#### DELETE `/api/v1/admin/notifications/channels/{channel_id}`

- Operation id: `delete_channel_api_v1_admin_notifications_channels__channel_id__delete`
- Summary: Delete Channel
- Parameters: `channel_id` (path, required), `If-Match` (header)
- Responses: `204` no body; `422` `HTTPValidationError`

#### POST `/api/v1/admin/notifications/channels/{channel_id}/test`

- Operation id: `test_channel_api_v1_admin_notifications_channels__channel_id__test_post`
- Summary: Test Channel
- Parameters: `channel_id` (path, required)
- Responses: `200` `ChannelTestResult`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/notifications/deliveries`

- Operation id: `list_deliveries_api_v1_admin_notifications_deliveries_get`
- Summary: List Deliveries
- Parameters: `status` (query), `channel_id` (query), `limit` (query)
- Responses: `200` `DeliveryList`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/notifications/subscriptions`

- Operation id: `list_subscriptions_api_v1_admin_notifications_subscriptions_get`
- Summary: List Subscriptions
- Responses: `200` `SubscriptionList`

#### POST `/api/v1/admin/notifications/subscriptions`

- Operation id: `create_subscription_api_v1_admin_notifications_subscriptions_post`
- Summary: Create Subscription
- Request body: application/json: `object` (required)
- Responses: `201` `SubscriptionView`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/notifications/subscriptions/{subscription_id}`

- Operation id: `get_subscription_api_v1_admin_notifications_subscriptions__subscription_id__get`
- Summary: Get Subscription
- Parameters: `subscription_id` (path, required)
- Responses: `200` `SubscriptionView`; `422` `HTTPValidationError`

#### PUT `/api/v1/admin/notifications/subscriptions/{subscription_id}`

- Operation id: `replace_subscription_api_v1_admin_notifications_subscriptions__subscription_id__put`
- Summary: Replace Subscription
- Parameters: `subscription_id` (path, required), `If-Match` (header)
- Request body: application/json: `object` (required)
- Responses: `200` `SubscriptionView`; `422` `HTTPValidationError`

#### DELETE `/api/v1/admin/notifications/subscriptions/{subscription_id}`

- Operation id: `delete_subscription_api_v1_admin_notifications_subscriptions__subscription_id__delete`
- Summary: Delete Subscription
- Parameters: `subscription_id` (path, required), `If-Match` (header)
- Responses: `204` no body; `422` `HTTPValidationError`

### Tag: admin-platform-budgets

#### GET `/api/v1/admin/platform/budgets`

- Operation id: `list_budgets_api_v1_admin_platform_budgets_get`
- Summary: List Budgets
- Parameters: `include_retired` (query), `limit` (query)
- Responses: `200` `BudgetPage`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/platform/budgets`

- Operation id: `create_budget_api_v1_admin_platform_budgets_post`
- Summary: Create Budget
- Request body: application/json: `SpendBudget` (required)
- Responses: `201` `BudgetView`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/platform/budgets/{budget_id}`

- Operation id: `get_budget_api_v1_admin_platform_budgets__budget_id__get`
- Summary: Get Budget
- Parameters: `budget_id` (path, required)
- Responses: `200` `BudgetView`; `422` `HTTPValidationError`

#### PUT `/api/v1/admin/platform/budgets/{budget_id}`

- Operation id: `replace_budget_api_v1_admin_platform_budgets__budget_id__put`
- Summary: Replace Budget
- Parameters: `budget_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `SpendBudget` (required)
- Responses: `200` `BudgetView`; `422` `HTTPValidationError`

#### DELETE `/api/v1/admin/platform/budgets/{budget_id}`

- Operation id: `delete_budget_api_v1_admin_platform_budgets__budget_id__delete`
- Summary: Delete Budget
- Parameters: `budget_id` (path, required), `If-Match` (header, required)
- Responses: `200` `BudgetView`; `422` `HTTPValidationError`

### Tag: admin-platform-domains

#### GET `/api/v1/admin/platform/domains`

- Operation id: `list_domains_api_v1_admin_platform_domains_get`
- Summary: List Domains
- Parameters: `include_retired` (query), `limit` (query)
- Responses: `200` `DomainPage`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/platform/domains`

- Operation id: `create_domain_api_v1_admin_platform_domains_post`
- Summary: Create Domain
- Request body: application/json: `DomainDefinition` (required)
- Responses: `201` `neurosphere_api__admin__platform__models__DomainView`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/platform/domains/{domain_id}`

- Operation id: `get_domain_api_v1_admin_platform_domains__domain_id__get`
- Summary: Get Domain
- Parameters: `domain_id` (path, required)
- Responses: `200` `neurosphere_api__admin__platform__models__DomainView`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/platform/domains/{domain_id}/retire`

- Operation id: `retire_domain_api_v1_admin_platform_domains__domain_id__retire_post`
- Summary: Retire Domain
- Parameters: `domain_id` (path, required), `If-Match` (header, required)
- Responses: `200` `neurosphere_api__admin__platform__models__DomainView`; `422` `HTTPValidationError`

### Tag: admin-platform-price-sheets

#### GET `/api/v1/admin/platform/price-sheets`

- Operation id: `list_price_sheets_api_v1_admin_platform_price_sheets_get`
- Summary: List Price Sheets
- Responses: `200` `PriceSheetPage`

#### POST `/api/v1/admin/platform/price-sheets`

- Operation id: `upload_price_sheet_api_v1_admin_platform_price_sheets_post`
- Summary: Upload Price Sheet
- Request body: application/json: `PriceSheetUpload` (required)
- Responses: `201` `PriceSheetUploadView`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/platform/price-sheets/{snapshot_id}`

- Operation id: `get_price_sheet_api_v1_admin_platform_price_sheets__snapshot_id__get`
- Summary: Get Price Sheet
- Parameters: `snapshot_id` (path, required)
- Responses: `200` `PriceSheetView`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/platform/price-sheets/{snapshot_id}/coverage`

- Operation id: `get_price_sheet_coverage_api_v1_admin_platform_price_sheets__snapshot_id__coverage_get`
- Summary: Get Price Sheet Coverage
- Parameters: `snapshot_id` (path, required)
- Responses: `200` `CoverageView`; `422` `HTTPValidationError`

### Tag: admin-platform-residency

#### GET `/api/v1/admin/platform/residency`

- Operation id: `residency_report_api_v1_admin_platform_residency_get`
- Summary: Residency Report
- Responses: `200` `ResidencyReportView`

### Tag: admin-platform-review-policy

#### GET `/api/v1/admin/platform/review-policy`

- Operation id: `get_review_policy_api_v1_admin_platform_review_policy_get`
- Summary: Get Review Policy
- Responses: `200` `ReviewPolicyView`

#### PUT `/api/v1/admin/platform/review-policy`

- Operation id: `put_review_policy_api_v1_admin_platform_review_policy_put`
- Summary: Put Review Policy
- Parameters: `If-Match` (header, required)
- Request body: application/json: `ReviewPolicyDocument` (required)
- Responses: `200` `ReviewPolicyWriteView`; `422` `HTTPValidationError`

### Tag: admin-producers

#### GET `/api/v1/admin/sources/producers`

- Operation id: `list_producers_api_v1_admin_sources_producers_get`
- Summary: List Producers
- Parameters: `limit` (query)
- Responses: `200` `ProducerPage`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/sources/producers`

- Operation id: `create_producer_api_v1_admin_sources_producers_post`
- Summary: Create Producer
- Request body: application/json: `ProducerCreateRequest` (required)
- Responses: `201` `ProducerSecretIssued`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/sources/producers/{producer_id}`

- Operation id: `get_producer_api_v1_admin_sources_producers__producer_id__get`
- Summary: Get Producer
- Parameters: `producer_id` (path, required)
- Responses: `200` `ProducerView`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/sources/producers/{producer_id}/disable`

- Operation id: `disable_producer_api_v1_admin_sources_producers__producer_id__disable_post`
- Summary: Disable Producer
- Parameters: `producer_id` (path, required), `If-Match` (header)
- Responses: `200` `ProducerView`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/sources/producers/{producer_id}/enable`

- Operation id: `enable_producer_api_v1_admin_sources_producers__producer_id__enable_post`
- Summary: Enable Producer
- Parameters: `producer_id` (path, required), `If-Match` (header)
- Responses: `200` `ProducerView`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/sources/producers/{producer_id}/rotate`

- Operation id: `rotate_producer_api_v1_admin_sources_producers__producer_id__rotate_post`
- Summary: Rotate Producer
- Parameters: `producer_id` (path, required), `If-Match` (header)
- Responses: `200` `ProducerSecretIssued`; `422` `HTTPValidationError`

### Tag: admin-quarantine

#### GET `/api/v1/admin/quarantine`

- Operation id: `list_quarantine_api_v1_admin_quarantine_get`
- Summary: List Quarantine
- Parameters: `reason` (query), `date` (query), `limit` (query), `cursor` (query)
- Responses: `200` `QuarantinePageView`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/quarantine/{doc_id}`

- Operation id: `get_quarantine_record_api_v1_admin_quarantine__doc_id__get`
- Summary: Get Quarantine Record
- Parameters: `doc_id` (path, required)
- Responses: `200` `QuarantineRecordView`; `422` `HTTPValidationError`

### Tag: admin-system

#### GET `/api/v1/admin/system/checklist`

- Operation id: `system_checklist_api_v1_admin_system_checklist_get`
- Summary: System Checklist
- Responses: `200` `ChecklistPage`

#### GET `/api/v1/admin/system/status`

- Operation id: `system_status_api_v1_admin_system_status_get`
- Summary: System Status
- Responses: `200` `neurosphere_api__admin__system__models__SystemStatus`

### Tag: admin-system-settings

#### GET `/api/v1/admin/system/settings`

- Operation id: `list_settings_api_v1_admin_system_settings_get`
- Summary: List Settings
- Responses: `200` `SettingsPage`

#### GET `/api/v1/admin/system/settings/{key}`

- Operation id: `get_setting_api_v1_admin_system_settings__key__get`
- Summary: Get Setting
- Parameters: `key` (path, required)
- Responses: `200` `SettingView`; `422` `HTTPValidationError`

#### PUT `/api/v1/admin/system/settings/{key}`

- Operation id: `put_setting_api_v1_admin_system_settings__key__put`
- Summary: Put Setting
- Parameters: `key` (path, required), `If-Match` (header)
- Request body: application/json: `object` (optional)
- Responses: `200` `SettingWriteResult`; `422` `HTTPValidationError`

### Tag: agent-identity

#### GET `/api/v1/agent-identity/domains/{domain}/aliases`

- Operation id: `read_alias_api_v1_agent_identity_domains__domain__aliases_get`
- Summary: Read Alias
- Parameters: `domain` (path, required), `source_id` (query, required), `external_agent_id` (query, required)
- Responses: `200` `AliasView`; `422` `HTTPValidationError`

#### PUT `/api/v1/agent-identity/domains/{domain}/aliases`

- Operation id: `declare_alias_api_v1_agent_identity_domains__domain__aliases_put`
- Summary: Declare Alias
- Description: Declare (or repoint) the alias from an external agent id seen in telemetry to a catalog agent of this domain. A previous active alias for the same key is retired first. `reresolve_needed` is true when events already processed must be re-resolved with the returned operator job (`python -m neurosphere_workers.agent_identity reresolve`).
- Parameters: `domain` (path, required)
- Request body: application/json: `AliasDeclareRequest` (required)
- Responses: `200` `AliasDeclareView`; `422` `HTTPValidationError`

### Tag: alert-rules

#### GET `/api/v1/admin/alert-rules`

- Operation id: `list_rules_api_v1_admin_alert_rules_get`
- Summary: List Rules
- Responses: `200` `RuleList`

#### POST `/api/v1/admin/alert-rules`

- Operation id: `create_rule_api_v1_admin_alert_rules_post`
- Summary: Create Rule
- Request body: application/json: `RuleCreateBody` (required)
- Responses: `201` `RuleView`; `422` `HTTPValidationError`

#### GET `/api/v1/admin/alert-rules/{alert_rule_id}`

- Operation id: `get_rule_api_v1_admin_alert_rules__alert_rule_id__get`
- Summary: Get Rule
- Parameters: `alert_rule_id` (path, required)
- Responses: `200` `RuleView`; `422` `HTTPValidationError`

#### PUT `/api/v1/admin/alert-rules/{alert_rule_id}`

- Operation id: `update_rule_api_v1_admin_alert_rules__alert_rule_id__put`
- Summary: Update Rule
- Parameters: `alert_rule_id` (path, required), `If-Match` (header)
- Request body: application/json: `RuleBody` (required)
- Responses: `200` `RuleView`; `422` `HTTPValidationError`

#### POST `/api/v1/admin/alert-rules/{alert_rule_id}/disable`

- Operation id: `disable_rule_api_v1_admin_alert_rules__alert_rule_id__disable_post`
- Summary: Disable Rule
- Parameters: `alert_rule_id` (path, required), `If-Match` (header)
- Responses: `200` `RuleView`; `422` `HTTPValidationError`

### Tag: attestation

#### GET `/api/v1/catalog/attestations/domains/{domain}/campaigns`

- Operation id: `list_campaigns_api_v1_catalog_attestations_domains__domain__campaigns_get`
- Summary: List Campaigns
- Parameters: `domain` (path, required), `status` (query), `limit` (query)
- Responses: `200` `CampaignList`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/attestations/domains/{domain}/campaigns`

- Operation id: `create_campaign_api_v1_catalog_attestations_domains__domain__campaigns_post`
- Summary: Create Campaign
- Parameters: `domain` (path, required)
- Request body: application/json: `CampaignBody` (required)
- Responses: `201` `CampaignView`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/attestations/domains/{domain}/campaigns/{campaign_id}`

- Operation id: `get_campaign_api_v1_catalog_attestations_domains__domain__campaigns__campaign_id__get`
- Summary: Get Campaign
- Parameters: `domain` (path, required), `campaign_id` (path, required)
- Responses: `200` `CampaignView`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/attestations/domains/{domain}/campaigns/{campaign_id}/activate`

- Operation id: `activate_campaign_api_v1_catalog_attestations_domains__domain__campaigns__campaign_id__activate_post`
- Summary: Activate Campaign
- Parameters: `domain` (path, required), `campaign_id` (path, required), `If-Match` (header)
- Responses: `200` `CampaignView`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/attestations/domains/{domain}/campaigns/{campaign_id}/close`

- Operation id: `close_campaign_api_v1_catalog_attestations_domains__domain__campaigns__campaign_id__close_post`
- Summary: Close Campaign
- Parameters: `domain` (path, required), `campaign_id` (path, required), `If-Match` (header)
- Responses: `200` `CampaignView`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/attestations/domains/{domain}/campaigns/{campaign_id}/evidence`

- Operation id: `campaign_evidence_api_v1_catalog_attestations_domains__domain__campaigns__campaign_id__evidence_get`
- Summary: Campaign Evidence
- Parameters: `domain` (path, required), `campaign_id` (path, required)
- Responses: `200` `EvidenceView`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/attestations/domains/{domain}/obligations`

- Operation id: `list_obligations_api_v1_catalog_attestations_domains__domain__obligations_get`
- Summary: List Obligations
- Parameters: `domain` (path, required), `mine` (query), `campaign_id` (query), `status` (query), `after` (query), `limit` (query)
- Responses: `200` `ObligationList`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/attestations/domains/{domain}/obligations/{attestation_id}`

- Operation id: `get_obligation_api_v1_catalog_attestations_domains__domain__obligations__attestation_id__get`
- Summary: Get Obligation
- Parameters: `domain` (path, required), `attestation_id` (path, required)
- Responses: `200` `ObligationView`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/attestations/domains/{domain}/obligations/{attestation_id}/attest`

- Operation id: `attest_api_v1_catalog_attestations_domains__domain__obligations__attestation_id__attest_post`
- Summary: Attest
- Parameters: `domain` (path, required), `attestation_id` (path, required), `If-Match` (header)
- Request body: application/json: `AttestBody` (required)
- Responses: `200` `ObligationView`; `422` `HTTPValidationError`

### Tag: audit

#### GET `/api/v1/audit/chains/{chain_id}/records`

- Operation id: `list_audit_records_api_v1_audit_chains__chain_id__records_get`
- Summary: List Audit Records
- Parameters: `chain_id` (path, required), `cursor` (query), `page_size` (query)
- Responses: `200` `Page_AuditRecord_`; `422` `HTTPValidationError`

#### GET `/api/v1/audit/chains/{chain_id}/verify`

- Operation id: `verify_audit_chain_api_v1_audit_chains__chain_id__verify_get`
- Summary: Verify Audit Chain
- Parameters: `chain_id` (path, required)
- Responses: `200` `ChainVerification`; `422` `HTTPValidationError`

#### GET `/api/v1/audit/denials`

- Operation id: `list_audit_denials_api_v1_audit_denials_get`
- Summary: List Audit Denials
- Parameters: `cursor` (query), `page_size` (query)
- Responses: `200` `Page_AuditRecord_`; `422` `HTTPValidationError`

#### GET `/api/v1/audit/export`

- Operation id: `export_audit_records_api_v1_audit_export_get`
- Summary: Export Audit Records
- Parameters: `format` (query), `since` (query, required), `until` (query, required), `domain` (query), `operation` (query), `kind` (query), `outcome` (query), `actor` (query), `correlation_id` (query)
- Responses: `200` no body; `422` `HTTPValidationError`

#### GET `/api/v1/audit/search`

- Operation id: `search_audit_records_api_v1_audit_search_get`
- Summary: Search Audit Records
- Parameters: `cursor` (query), `page_size` (query), `since` (query, required), `until` (query, required), `domain` (query), `operation` (query), `kind` (query), `outcome` (query), `actor` (query), `correlation_id` (query)
- Responses: `200` `AuditSearchPage`; `422` `HTTPValidationError`

#### GET `/api/v1/audit/siem/status`

- Operation id: `audit_siem_status_api_v1_audit_siem_status_get`
- Summary: Audit Siem Status
- Responses: `200` `AuditSiemStatus`

#### GET `/audit/chains/{chain_id}/records`

**Deprecated**

- Operation id: `list_audit_records_audit_chains__chain_id__records_get`
- Summary: List Audit Records
- Parameters: `chain_id` (path, required), `cursor` (query), `page_size` (query)
- Responses: `200` `Page_AuditRecord_`; `422` `HTTPValidationError`

#### GET `/audit/chains/{chain_id}/verify`

**Deprecated**

- Operation id: `verify_audit_chain_audit_chains__chain_id__verify_get`
- Summary: Verify Audit Chain
- Parameters: `chain_id` (path, required)
- Responses: `200` `ChainVerification`; `422` `HTTPValidationError`

### Tag: cards

#### GET `/api/v1/cards/domains/{domain}/agent-versions/{subject_id}`

- Operation id: `agent_card_api_v1_cards_domains__domain__agent_versions__subject_id__get`
- Summary: Agent Card
- Parameters: `domain` (path, required), `subject_id` (path, required)
- Responses: `200` `CardView`; `422` `HTTPValidationError`

#### GET `/api/v1/cards/domains/{domain}/exports/agent-versions/{subject_id}`

- Operation id: `export_agent_card_api_v1_cards_domains__domain__exports_agent_versions__subject_id__get`
- Summary: Export Agent Card
- Parameters: `domain` (path, required), `subject_id` (path, required), `format` (query)
- Responses: `200` no body; `422` `HTTPValidationError`

#### GET `/api/v1/cards/domains/{domain}/exports/model-deployments/{subject_id}`

- Operation id: `export_model_card_api_v1_cards_domains__domain__exports_model_deployments__subject_id__get`
- Summary: Export Model Card
- Parameters: `domain` (path, required), `subject_id` (path, required), `format` (query)
- Responses: `200` no body; `422` `HTTPValidationError`

#### GET `/api/v1/cards/domains/{domain}/model-deployments/{subject_id}`

- Operation id: `model_card_api_v1_cards_domains__domain__model_deployments__subject_id__get`
- Summary: Model Card
- Parameters: `domain` (path, required), `subject_id` (path, required)
- Responses: `200` `CardView`; `422` `HTTPValidationError`

### Tag: catalog

#### POST `/api/v1/catalog/access/could`

- Operation id: `who_could_api_v1_catalog_access_could_post`
- Summary: Who could access these data assets
- Description: Which in-scope agents, tools, services and MCP servers could use the selected data assets through the entitlements of their run-as identities (who could), beside the observed reads and writes of the access query (who did). Each row names the identity, the entitlement (grant kind, role or permission, access, plane, scope, source, last observed), the asset and the tier that decided its sensitivity, and a did flag that says whether observed reads or writes show use in the window (null when unknown). The answer is always partial: coverage lists identities by collection state, subjects with no run-as identity, the planes collected and the freshness, and states that permissions inside data services are mostly not collected. With no identity collected the response carries coverage and no rows, which is not the same as no one. A truncated result is partial: truncated_reason says which bound stopped the walk. Only in-scope assets, identities and subjects appear, and a hidden or rejected edge never counts. Scope comes only from the caller's identity; domain_ids narrows within it. Each call appends one allowed-read audit record holding the domains read and the result count only.
- Request body: application/json: `CouldRequest` (required)
- Responses: `200` `CouldResponse`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/access/dependents`

- Operation id: `dependents_api_v1_catalog_access_dependents_post`
- Summary: Entities affected when a node fails
- Description: Entities that depend on a failing service or tool (blast radius), grouped by distance (max_depth 1 to 5; any other value answers 422 with a reason code), each with the relation path. Results are observed or curated edges, not entitlements. A truncated result is partial: truncated_reason says which bound stopped the walk. Only in-scope entities appear. Each call appends one allowed-read audit record holding the domains read and the result count only.
- Request body: application/json: `AccessDependentsRequest` (required)
- Responses: `200` `AccessDependentsResponse`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/access/query`

- Operation id: `access_query_api_v1_catalog_access_query_post`
- Summary: Who reads or writes these data assets
- Description: Which in-scope agents and tools read or wrote the selected data assets. Results are observed edges (who did), not entitlements (who could). An empty sensitivity_categories list or a null value on an asset means not assessed, never no; such assets are listed under unassessed_assets only when include_unassessed is true. When region_group and residency_regions are both given, their regions are unioned. residency_regions values are validated against the known-region list for the caller's cloud; an unknown region answers 422 with reason unknown_region. The eu group is a NeuroSphere classification of Azure region locations and implies nothing about compliance. A truncated result is partial: truncated_reason says which bound stopped the scan and assets_scanned how many assets were examined. Scope comes only from the caller's identity; domain_ids narrows within it. Each call appends one allowed-read audit record holding the domains read and the result count only.
- Request body: application/json: `AccessQueryRequest` (required)
- Responses: `200` `AccessQueryResponse`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/access/region-groups`

- Operation id: `region_groups_api_v1_catalog_access_region_groups_get`
- Summary: Region groups available to the access query
- Description: Region group names and their member regions for the caller's cloud (the Government cloud has none). The eu group is a NeuroSphere classification of Azure region locations and implies nothing about compliance.
- Responses: `200` `RegionGroupsResponse`

#### GET `/api/v1/catalog/completeness`

- Operation id: `completeness_api_v1_catalog_completeness_get`
- Summary: Registration metadata completeness of active agents
- Description: Counts and ratios of registered (active) agents in the caller's readable domains that carry an owner, a version label and capability tags. A ratio is null when there are no agents. Each metric states its basis; a metric whose field the contract lacks is `unavailable` with a reason code. The numbers describe metadata presence inside a bounded scan and say nothing about quality or compliance; `truncated` marks a partial result.
- Responses: `200` `CompletenessResponse`

#### POST `/api/v1/catalog/edge-assertions`

- Operation id: `assert_edge_api_v1_catalog_edge_assertions_post`
- Summary: Assert a declared catalog edge
- Description: Assert one declared edge: `owned_by` (agent, tool, service, model deployment or grounding source to an owner), `reads` or `writes` (agent to grounding source). Any other relation or entity type is 422 with a reason code (`relation_not_allowed`, `source_type_not_allowed`, `target_type_not_allowed`, `invalid_entity_id`). An id naming another cloud or customer is 403 `scope_mismatch`. The caller needs `catalog.curate` on the source entity's domain (403 `domain_not_curatable`); a source or target that is missing or outside the caller's scope is 404 `source_not_found` or `target_not_found`. The edge id is deterministic, the provenance method is `declared`, the status `asserted`, and the evidence id `declared:<correlation>`. Asserting an edge that already exists returns it unchanged with `created` false (200); a new edge is 201. Every refusal appends a denial record and stores nothing.
- Request body: application/json: `EdgeAssertionRequest` (required)
- Responses: `201` `EdgeAssertionResponse`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/entities`

- Operation id: `list_entities_api_v1_catalog_entities_get`
- Summary: List Entities
- Parameters: `entity_type` (query), `domain_id` (query), `lifecycle` (query), `page_size` (query), `cursor` (query)
- Responses: `200` `Page_Union_Person__Agent__AgentVersion__ModelDeployment__GroundingSource__Tool__Service__Domain__Owner__Policy__RecommendationReference__RunReference__Grant__McpServer__WorkloadIdentity__`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/entities`

- Operation id: `create_entity_api_v1_catalog_entities_post`
- Summary: Create Entity
- Request body: application/json: `object` (required)
- Responses: `201` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/entities/{entity_id}`

- Operation id: `get_entity_api_v1_catalog_entities__entity_id__get`
- Summary: Get Entity
- Parameters: `entity_id` (path, required)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### PUT `/api/v1/catalog/entities/{entity_id}`

- Operation id: `update_entity_api_v1_catalog_entities__entity_id__put`
- Summary: Update Entity
- Parameters: `entity_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `object` (required)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/entities/{entity_id}/deprecate`

- Operation id: `deprecate_entity_api_v1_catalog_entities__entity_id__deprecate_post`
- Summary: Deprecate Entity
- Parameters: `entity_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `DeprecateRequest` or `null` (optional)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/entities/{entity_id}/recertify`

- Operation id: `recertify_owner_api_v1_catalog_entities__entity_id__recertify_post`
- Summary: Recertify Owner
- Parameters: `entity_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `RecertifyRequest` (required)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/export`

- Operation id: `export_api_v1_catalog_export_get`
- Summary: Export
- Parameters: `entity_type` (query), `domain_id` (query), `lifecycle` (query), `page_size` (query), `cursor` (query)
- Responses: `200` `ExportPage`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/grants/{entity_id}/publication`

- Operation id: `record_publication_api_v1_catalog_grants__entity_id__publication_post`
- Summary: Record Publication
- Parameters: `entity_id` (path, required)
- Request body: application/json: `PublicationRecordBody` (required)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/grants/{entity_id}/publish`

- Operation id: `publish_grant_api_v1_catalog_grants__entity_id__publish_post`
- Summary: Publish Grant
- Parameters: `entity_id` (path, required)
- Request body: application/json: `GrantPublishBody` (required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/grants/{entity_id}/unpublish`

- Operation id: `unpublish_grant_api_v1_catalog_grants__entity_id__unpublish_post`
- Summary: Unpublish Grant
- Parameters: `entity_id` (path, required)
- Request body: application/json: `GrantUnpublishBody` (required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/identity/domains/{domain}/run-as`

- Operation id: `declare_run_as_api_v1_catalog_identity_domains__domain__run_as_post`
- Summary: Declare a run-as identity
- Description: Declare the workload identity an agent, agent version, tool, service or MCP server runs as. The identity is named by kind and a client id (GUID) and/or an Azure resource id; its canonical id is derived from cloud, customer and the client id (or, without one, the resource id), so declaring it again reuses the entity. A new identity is created with discovery `declared`; an existing one is never changed here. The `runs_as` edge is declared and asserted on the subject's domain. The caller needs `catalog.curate` on the path domain (403 `domain_not_curatable`, rechecked at execution). A subject outside the caller's scope or the path domain is 404 `subject_not_found`; an id naming another cloud or customer is 403 `scope_mismatch`; a subject type that cannot run as an identity is 422 `subject_type_not_allowed`; a malformed client or resource id is 422 `invalid_identity_ref`; an identity id registered outside the caller's scope is 409 `identity_not_in_scope`. Cloud, customer or domain keys in the body are ignored. A new edge answers 201, a repeat 200. Every refusal appends a denial record and stores nothing.
- Parameters: `domain` (path, required)
- Request body: application/json: `RunAsRequest` (required)
- Responses: `201` `RunAsResponse`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/identity/domains/{domain}/subjects/{entity_id}`

- Operation id: `subject_identities_api_v1_catalog_identity_domains__domain__subjects__entity_id__get`
- Summary: Run-as identities and entitlements of a subject
- Description: The run-as identities of one subject, each with its entitlements (who COULD access what: grant kind, role or permission, plane, access, source, first and last observed, end date) and its collection state (`collected`, `partial`, `not_collected`, `failed` with a reason). `not_collected` means unknown, never 'no access'. Entitlement targets outside the caller's scope are omitted entirely; `unmatched_targets` counts grants whose target is not a catalog entity. Needs `data.read` on the path domain; a subject that is missing, outside the caller's scope or in another domain is 404 `subject_not_found`. Each call appends one allowed-read audit record holding the domains read and the identity count only.
- Parameters: `domain` (path, required), `entity_id` (path, required)
- Responses: `200` `SubjectIdentityResponse`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/import`

- Operation id: `import_entities_api_v1_catalog_import_post`
- Summary: Import Entities
- Request body: application/json: `ImportRequest` (required)
- Responses: `200` `ImportResult`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/labels/domains/{domain}/mappings`

- Operation id: `list_mappings_api_v1_catalog_labels_domains__domain__mappings_get`
- Summary: Label mappings of a domain
- Description: The label mappings of one domain: each maps customer labels of one system to NeuroSphere sensitivity categories and, optionally, a classification. Needs `data.read` on the path domain; an unreadable domain is 404.
- Parameters: `domain` (path, required)
- Responses: `200` `MappingList`; `422` `HTTPValidationError`

#### PUT `/api/v1/catalog/labels/domains/{domain}/mappings/{mapping_id}`

- Operation id: `put_mapping_api_v1_catalog_labels_domains__domain__mappings__mapping_id__put`
- Summary: Create or replace a label mapping
- Description: Create or replace one label mapping. A create sends no `If-Match` (409 `admin_config_exists` if the id exists); a replace sends the stored ETag in `If-Match` (422 `precondition_required` without it, 409 `admin_config_modified` when it changed). The caller needs `catalog.curate` on the path domain (403 `domain_not_curatable`, rechecked at execution). Cloud, customer and domain keys in the body are ignored. Every write and every refusal is audited.
- Parameters: `domain` (path, required), `mapping_id` (path, required), `If-Match` (header)
- Request body: application/json: `MappingPut` (required)
- Responses: `200` `MappingView`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/labels/domains/{domain}/status`

- Operation id: `label_status_api_v1_catalog_labels_domains__domain__status_get`
- Summary: Customer label coverage
- Description: How far customer labels reach in one domain: per system (Purview, Unity Catalog) connected, partial or not connected, with the reason, assets matched out of assets in scope, labels no mapping covers, the last successful read and known limits. Purview is retiring (end of support 2027-11-12) and Government has no label support, shown as not connected. Needs `data.read` on the path domain. `connected` never means the data is classified correctly.
- Parameters: `domain` (path, required)
- Responses: `200` `StatusResponse`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/labels/domains/{domain}/unmapped`

- Operation id: `list_unmapped_api_v1_catalog_labels_domains__domain__unmapped_get`
- Summary: Customer labels no mapping covers
- Description: Customer labels seen on the domain's assets that no mapping covers, with the number of assets carrying each. Unmapped labels never change an effective value. Needs `data.read`.
- Parameters: `domain` (path, required)
- Responses: `200` `UnmappedList`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/lineage-export/domains/{domain}/drafts`

**Preview/unverified**

- Operation id: `draft_lineage_push_api_v1_catalog_lineage_export_domains__domain__drafts_post`
- Summary: Draft a lineage push
- Description: Draft a `lineage_push` action intent whose diff is the export the preview shows. The intent needs approval by someone other than the requester, and the confirmation binds the export digest. Where no write connector is registered the intent is advisory and nothing is written. Needs `action.propose` on the path domain; scope keys in the body are ignored.
- Parameters: `domain` (path, required)
- Request body: application/json: `LineageDraftBody` (required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/lineage-export/domains/{domain}/preview`

**Preview/unverified**

- Operation id: `preview_lineage_export_api_v1_catalog_lineage_export_domains__domain__preview_get`
- Summary: Preview a lineage push
- Description: What a lineage push for one domain would write: NeuroSphere's agent-to-data `reads` and `writes` edges whose grounding source has a reference in the target system, the objects the push would create (by name), skipped edge counts and whether push-back is available here. Only `asserted` and `curated` edges unless `include_inferred`; hidden edges never. Needs `data.read` on the path domain. Nothing is written.
- Parameters: `domain` (path, required), `target_system` (query, required), `include_inferred` (query)
- Responses: `200` `LineageExportPreview`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/lineage/impact`

- Operation id: `impact_api_v1_catalog_lineage_impact_post`
- Summary: Impact
- Request body: application/json: `LineageImpactRequest` (required)
- Responses: `200` `GraphResult`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/lineage/neighbors`

- Operation id: `neighbors_api_v1_catalog_lineage_neighbors_post`
- Summary: Neighbors
- Request body: application/json: `LineageNeighborsRequest` (required)
- Responses: `200` `GraphResult`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/mcp-servers/{entity_id}/publication`

- Operation id: `mcp_publication_status_api_v1_catalog_mcp_servers__entity_id__publication_get`
- Summary: Mcp Publication Status
- Description: Publication state of the server, the gateway resources it owns, and diagnostics.
- Parameters: `entity_id` (path, required)
- Responses: `200` `McpPublicationStatus`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/mcp-servers/{entity_id}/publication-record`

- Operation id: `record_mcp_publication_api_v1_catalog_mcp_servers__entity_id__publication_record_post`
- Summary: Record Mcp Publication
- Description: Record a succeeded, verified publication stage on the catalog McpServer.
- Parameters: `entity_id` (path, required)
- Request body: application/json: `McpPublicationRecordBody` (required)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/mcp-servers/{entity_id}/publish`

- Operation id: `publish_mcp_server_api_v1_catalog_mcp_servers__entity_id__publish_post`
- Summary: Publish Mcp Server
- Description: Draft the next publish stage (``publish``, or ``deny`` then ``change``).
- Parameters: `entity_id` (path, required)
- Request body: application/json: `McpPublishBody` (required)
- Responses: `201` `McpPublicationDraft`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/mcp-servers/{entity_id}/unpublish`

- Operation id: `unpublish_mcp_server_api_v1_catalog_mcp_servers__entity_id__unpublish_post`
- Summary: Unpublish Mcp Server
- Description: Draft the next unpublish stage (``deny``, then ``remove``).
- Parameters: `entity_id` (path, required)
- Request body: application/json: `McpUnpublishBody` (required)
- Responses: `201` `McpPublicationDraft`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/recertifications`

- Operation id: `recertifications_api_v1_catalog_recertifications_get`
- Summary: Recertifications
- Parameters: `within_days` (query), `include` (query), `page_size` (query), `cursor` (query)
- Responses: `200` `RecertificationPage`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/reconcile/stale-agents/confirm`

- Operation id: `stale_confirm_api_v1_catalog_reconcile_stale_agents_confirm_post`
- Summary: Stale Confirm
- Request body: application/json: `StaleAgentConfirm` (required)
- Responses: `200` `StaleAgentOutcome`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/reconcile/stale-agents/dry-run`

- Operation id: `stale_dry_run_api_v1_catalog_reconcile_stale_agents_dry_run_post`
- Summary: Stale Dry Run
- Request body: application/json: `StaleAgentRequest` (required)
- Responses: `200` `StaleAgentPlan`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/search`

- Operation id: `search_api_v1_catalog_search_post`
- Summary: Search
- Request body: application/json: `GraphSearchRequest` (required)
- Responses: `200` `GraphResult`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/undeclared-agents`

- Operation id: `undeclared_agents_api_v1_catalog_undeclared_agents_get`
- Summary: Telemetry-discovered agents awaiting registration
- Description: Draft agents the telemetry projection created that no steward has registered, with first and last seen taken from their edges. Registered (active), deprecated and non-telemetry drafts are absent. Candidates still in quarantine are not listed. Reads are bounded: `truncated` is true when the entity scan, the row cap or any edge scan hit its bound, so the list is partial. Scope comes only from the caller's identity; domain_id narrows within it.
- Parameters: `domain_id` (query)
- Responses: `200` `UndeclaredAgentsResponse`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/versions`

- Operation id: `list_versions_api_v1_catalog_versions_get`
- Summary: Revisions of a catalog entity
- Description: Stored revisions of one entity, newest first, bounded and paged (limit 1 to 100). Each item wraps the immutable EntityRevision with `reconstructed`: true marks the single current-state revision synthesized for an entity written before revisions existed (never stored, no earlier version is invented). `gaps` lists entity versions with no stored revision, for example after a failed revision write. An entity outside the caller's scope is 404, the same answer as a missing one.
- Parameters: `entity_id` (query, required), `limit` (query), `cursor` (query)
- Responses: `200` `RevisionListResponse`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/versions/diff`

- Operation id: `diff_versions_api_v1_catalog_versions_diff_get`
- Summary: Diff between two revisions of a catalog entity
- Description: Field-level changes between two stored revisions of one entity (from < to), with added and removed capabilities and tags called out. Data scopes are reads/writes edges, not entity fields, so they are not part of the diff. A missing revision is 404 `revision_not_found`; from >= to is 422 `revision_range_invalid`.
- Parameters: `entity_id` (query, required), `from` (query, required), `to` (query, required)
- Responses: `200` `EntityRevisionDiff`; `422` `HTTPValidationError`

#### POST `/catalog/access/could`

**Deprecated**

- Operation id: `who_could_catalog_access_could_post`
- Summary: Who could access these data assets
- Description: Which in-scope agents, tools, services and MCP servers could use the selected data assets through the entitlements of their run-as identities (who could), beside the observed reads and writes of the access query (who did). Each row names the identity, the entitlement (grant kind, role or permission, access, plane, scope, source, last observed), the asset and the tier that decided its sensitivity, and a did flag that says whether observed reads or writes show use in the window (null when unknown). The answer is always partial: coverage lists identities by collection state, subjects with no run-as identity, the planes collected and the freshness, and states that permissions inside data services are mostly not collected. With no identity collected the response carries coverage and no rows, which is not the same as no one. A truncated result is partial: truncated_reason says which bound stopped the walk. Only in-scope assets, identities and subjects appear, and a hidden or rejected edge never counts. Scope comes only from the caller's identity; domain_ids narrows within it. Each call appends one allowed-read audit record holding the domains read and the result count only.
- Request body: application/json: `CouldRequest` (required)
- Responses: `200` `CouldResponse`; `422` `HTTPValidationError`

#### POST `/catalog/access/dependents`

**Deprecated**

- Operation id: `dependents_catalog_access_dependents_post`
- Summary: Entities affected when a node fails
- Description: Entities that depend on a failing service or tool (blast radius), grouped by distance (max_depth 1 to 5; any other value answers 422 with a reason code), each with the relation path. Results are observed or curated edges, not entitlements. A truncated result is partial: truncated_reason says which bound stopped the walk. Only in-scope entities appear. Each call appends one allowed-read audit record holding the domains read and the result count only.
- Request body: application/json: `AccessDependentsRequest` (required)
- Responses: `200` `AccessDependentsResponse`; `422` `HTTPValidationError`

#### POST `/catalog/access/query`

**Deprecated**

- Operation id: `access_query_catalog_access_query_post`
- Summary: Who reads or writes these data assets
- Description: Which in-scope agents and tools read or wrote the selected data assets. Results are observed edges (who did), not entitlements (who could). An empty sensitivity_categories list or a null value on an asset means not assessed, never no; such assets are listed under unassessed_assets only when include_unassessed is true. When region_group and residency_regions are both given, their regions are unioned. residency_regions values are validated against the known-region list for the caller's cloud; an unknown region answers 422 with reason unknown_region. The eu group is a NeuroSphere classification of Azure region locations and implies nothing about compliance. A truncated result is partial: truncated_reason says which bound stopped the scan and assets_scanned how many assets were examined. Scope comes only from the caller's identity; domain_ids narrows within it. Each call appends one allowed-read audit record holding the domains read and the result count only.
- Request body: application/json: `AccessQueryRequest` (required)
- Responses: `200` `AccessQueryResponse`; `422` `HTTPValidationError`

#### GET `/catalog/access/region-groups`

**Deprecated**

- Operation id: `region_groups_catalog_access_region_groups_get`
- Summary: Region groups available to the access query
- Description: Region group names and their member regions for the caller's cloud (the Government cloud has none). The eu group is a NeuroSphere classification of Azure region locations and implies nothing about compliance.
- Responses: `200` `RegionGroupsResponse`

#### GET `/catalog/completeness`

**Deprecated**

- Operation id: `completeness_catalog_completeness_get`
- Summary: Registration metadata completeness of active agents
- Description: Counts and ratios of registered (active) agents in the caller's readable domains that carry an owner, a version label and capability tags. A ratio is null when there are no agents. Each metric states its basis; a metric whose field the contract lacks is `unavailable` with a reason code. The numbers describe metadata presence inside a bounded scan and say nothing about quality or compliance; `truncated` marks a partial result.
- Responses: `200` `CompletenessResponse`

#### POST `/catalog/edge-assertions`

**Deprecated**

- Operation id: `assert_edge_catalog_edge_assertions_post`
- Summary: Assert a declared catalog edge
- Description: Assert one declared edge: `owned_by` (agent, tool, service, model deployment or grounding source to an owner), `reads` or `writes` (agent to grounding source). Any other relation or entity type is 422 with a reason code (`relation_not_allowed`, `source_type_not_allowed`, `target_type_not_allowed`, `invalid_entity_id`). An id naming another cloud or customer is 403 `scope_mismatch`. The caller needs `catalog.curate` on the source entity's domain (403 `domain_not_curatable`); a source or target that is missing or outside the caller's scope is 404 `source_not_found` or `target_not_found`. The edge id is deterministic, the provenance method is `declared`, the status `asserted`, and the evidence id `declared:<correlation>`. Asserting an edge that already exists returns it unchanged with `created` false (200); a new edge is 201. Every refusal appends a denial record and stores nothing.
- Request body: application/json: `EdgeAssertionRequest` (required)
- Responses: `201` `EdgeAssertionResponse`; `422` `HTTPValidationError`

#### GET `/catalog/entities`

**Deprecated**

- Operation id: `list_entities_catalog_entities_get`
- Summary: List Entities
- Parameters: `entity_type` (query), `domain_id` (query), `lifecycle` (query), `page_size` (query), `cursor` (query)
- Responses: `200` `Page_Union_Person__Agent__AgentVersion__ModelDeployment__GroundingSource__Tool__Service__Domain__Owner__Policy__RecommendationReference__RunReference__Grant__McpServer__WorkloadIdentity__`; `422` `HTTPValidationError`

#### POST `/catalog/entities`

**Deprecated**

- Operation id: `create_entity_catalog_entities_post`
- Summary: Create Entity
- Request body: application/json: `object` (required)
- Responses: `201` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### GET `/catalog/entities/{entity_id}`

**Deprecated**

- Operation id: `get_entity_catalog_entities__entity_id__get`
- Summary: Get Entity
- Parameters: `entity_id` (path, required)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### PUT `/catalog/entities/{entity_id}`

**Deprecated**

- Operation id: `update_entity_catalog_entities__entity_id__put`
- Summary: Update Entity
- Parameters: `entity_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `object` (required)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### POST `/catalog/entities/{entity_id}/deprecate`

**Deprecated**

- Operation id: `deprecate_entity_catalog_entities__entity_id__deprecate_post`
- Summary: Deprecate Entity
- Parameters: `entity_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `DeprecateRequest` or `null` (optional)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### POST `/catalog/entities/{entity_id}/recertify`

**Deprecated**

- Operation id: `recertify_owner_catalog_entities__entity_id__recertify_post`
- Summary: Recertify Owner
- Parameters: `entity_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `RecertifyRequest` (required)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### GET `/catalog/export`

**Deprecated**

- Operation id: `export_catalog_export_get`
- Summary: Export
- Parameters: `entity_type` (query), `domain_id` (query), `lifecycle` (query), `page_size` (query), `cursor` (query)
- Responses: `200` `ExportPage`; `422` `HTTPValidationError`

#### POST `/catalog/grants/{entity_id}/publication`

**Deprecated**

- Operation id: `record_publication_catalog_grants__entity_id__publication_post`
- Summary: Record Publication
- Parameters: `entity_id` (path, required)
- Request body: application/json: `PublicationRecordBody` (required)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### POST `/catalog/grants/{entity_id}/publish`

**Deprecated**

- Operation id: `publish_grant_catalog_grants__entity_id__publish_post`
- Summary: Publish Grant
- Parameters: `entity_id` (path, required)
- Request body: application/json: `GrantPublishBody` (required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### POST `/catalog/grants/{entity_id}/unpublish`

**Deprecated**

- Operation id: `unpublish_grant_catalog_grants__entity_id__unpublish_post`
- Summary: Unpublish Grant
- Parameters: `entity_id` (path, required)
- Request body: application/json: `GrantUnpublishBody` (required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### POST `/catalog/identity/domains/{domain}/run-as`

**Deprecated**

- Operation id: `declare_run_as_catalog_identity_domains__domain__run_as_post`
- Summary: Declare a run-as identity
- Description: Declare the workload identity an agent, agent version, tool, service or MCP server runs as. The identity is named by kind and a client id (GUID) and/or an Azure resource id; its canonical id is derived from cloud, customer and the client id (or, without one, the resource id), so declaring it again reuses the entity. A new identity is created with discovery `declared`; an existing one is never changed here. The `runs_as` edge is declared and asserted on the subject's domain. The caller needs `catalog.curate` on the path domain (403 `domain_not_curatable`, rechecked at execution). A subject outside the caller's scope or the path domain is 404 `subject_not_found`; an id naming another cloud or customer is 403 `scope_mismatch`; a subject type that cannot run as an identity is 422 `subject_type_not_allowed`; a malformed client or resource id is 422 `invalid_identity_ref`; an identity id registered outside the caller's scope is 409 `identity_not_in_scope`. Cloud, customer or domain keys in the body are ignored. A new edge answers 201, a repeat 200. Every refusal appends a denial record and stores nothing.
- Parameters: `domain` (path, required)
- Request body: application/json: `RunAsRequest` (required)
- Responses: `201` `RunAsResponse`; `422` `HTTPValidationError`

#### GET `/catalog/identity/domains/{domain}/subjects/{entity_id}`

**Deprecated**

- Operation id: `subject_identities_catalog_identity_domains__domain__subjects__entity_id__get`
- Summary: Run-as identities and entitlements of a subject
- Description: The run-as identities of one subject, each with its entitlements (who COULD access what: grant kind, role or permission, plane, access, source, first and last observed, end date) and its collection state (`collected`, `partial`, `not_collected`, `failed` with a reason). `not_collected` means unknown, never 'no access'. Entitlement targets outside the caller's scope are omitted entirely; `unmatched_targets` counts grants whose target is not a catalog entity. Needs `data.read` on the path domain; a subject that is missing, outside the caller's scope or in another domain is 404 `subject_not_found`. Each call appends one allowed-read audit record holding the domains read and the identity count only.
- Parameters: `domain` (path, required), `entity_id` (path, required)
- Responses: `200` `SubjectIdentityResponse`; `422` `HTTPValidationError`

#### POST `/catalog/import`

**Deprecated**

- Operation id: `import_entities_catalog_import_post`
- Summary: Import Entities
- Request body: application/json: `ImportRequest` (required)
- Responses: `200` `ImportResult`; `422` `HTTPValidationError`

#### GET `/catalog/labels/domains/{domain}/mappings`

**Deprecated**

- Operation id: `list_mappings_catalog_labels_domains__domain__mappings_get`
- Summary: Label mappings of a domain
- Description: The label mappings of one domain: each maps customer labels of one system to NeuroSphere sensitivity categories and, optionally, a classification. Needs `data.read` on the path domain; an unreadable domain is 404.
- Parameters: `domain` (path, required)
- Responses: `200` `MappingList`; `422` `HTTPValidationError`

#### PUT `/catalog/labels/domains/{domain}/mappings/{mapping_id}`

**Deprecated**

- Operation id: `put_mapping_catalog_labels_domains__domain__mappings__mapping_id__put`
- Summary: Create or replace a label mapping
- Description: Create or replace one label mapping. A create sends no `If-Match` (409 `admin_config_exists` if the id exists); a replace sends the stored ETag in `If-Match` (422 `precondition_required` without it, 409 `admin_config_modified` when it changed). The caller needs `catalog.curate` on the path domain (403 `domain_not_curatable`, rechecked at execution). Cloud, customer and domain keys in the body are ignored. Every write and every refusal is audited.
- Parameters: `domain` (path, required), `mapping_id` (path, required), `If-Match` (header)
- Request body: application/json: `MappingPut` (required)
- Responses: `200` `MappingView`; `422` `HTTPValidationError`

#### GET `/catalog/labels/domains/{domain}/status`

**Deprecated**

- Operation id: `label_status_catalog_labels_domains__domain__status_get`
- Summary: Customer label coverage
- Description: How far customer labels reach in one domain: per system (Purview, Unity Catalog) connected, partial or not connected, with the reason, assets matched out of assets in scope, labels no mapping covers, the last successful read and known limits. Purview is retiring (end of support 2027-11-12) and Government has no label support, shown as not connected. Needs `data.read` on the path domain. `connected` never means the data is classified correctly.
- Parameters: `domain` (path, required)
- Responses: `200` `StatusResponse`; `422` `HTTPValidationError`

#### GET `/catalog/labels/domains/{domain}/unmapped`

**Deprecated**

- Operation id: `list_unmapped_catalog_labels_domains__domain__unmapped_get`
- Summary: Customer labels no mapping covers
- Description: Customer labels seen on the domain's assets that no mapping covers, with the number of assets carrying each. Unmapped labels never change an effective value. Needs `data.read`.
- Parameters: `domain` (path, required)
- Responses: `200` `UnmappedList`; `422` `HTTPValidationError`

#### POST `/catalog/lineage-export/domains/{domain}/drafts`

**Preview/unverified** **Deprecated**

- Operation id: `draft_lineage_push_catalog_lineage_export_domains__domain__drafts_post`
- Summary: Draft a lineage push
- Description: Draft a `lineage_push` action intent whose diff is the export the preview shows. The intent needs approval by someone other than the requester, and the confirmation binds the export digest. Where no write connector is registered the intent is advisory and nothing is written. Needs `action.propose` on the path domain; scope keys in the body are ignored.
- Parameters: `domain` (path, required)
- Request body: application/json: `LineageDraftBody` (required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### GET `/catalog/lineage-export/domains/{domain}/preview`

**Preview/unverified** **Deprecated**

- Operation id: `preview_lineage_export_catalog_lineage_export_domains__domain__preview_get`
- Summary: Preview a lineage push
- Description: What a lineage push for one domain would write: NeuroSphere's agent-to-data `reads` and `writes` edges whose grounding source has a reference in the target system, the objects the push would create (by name), skipped edge counts and whether push-back is available here. Only `asserted` and `curated` edges unless `include_inferred`; hidden edges never. Needs `data.read` on the path domain. Nothing is written.
- Parameters: `domain` (path, required), `target_system` (query, required), `include_inferred` (query)
- Responses: `200` `LineageExportPreview`; `422` `HTTPValidationError`

#### POST `/catalog/lineage/impact`

**Deprecated**

- Operation id: `impact_catalog_lineage_impact_post`
- Summary: Impact
- Request body: application/json: `LineageImpactRequest` (required)
- Responses: `200` `GraphResult`; `422` `HTTPValidationError`

#### POST `/catalog/lineage/neighbors`

**Deprecated**

- Operation id: `neighbors_catalog_lineage_neighbors_post`
- Summary: Neighbors
- Request body: application/json: `LineageNeighborsRequest` (required)
- Responses: `200` `GraphResult`; `422` `HTTPValidationError`

#### GET `/catalog/mcp-servers/{entity_id}/publication`

**Deprecated**

- Operation id: `mcp_publication_status_catalog_mcp_servers__entity_id__publication_get`
- Summary: Mcp Publication Status
- Description: Publication state of the server, the gateway resources it owns, and diagnostics.
- Parameters: `entity_id` (path, required)
- Responses: `200` `McpPublicationStatus`; `422` `HTTPValidationError`

#### POST `/catalog/mcp-servers/{entity_id}/publication-record`

**Deprecated**

- Operation id: `record_mcp_publication_catalog_mcp_servers__entity_id__publication_record_post`
- Summary: Record Mcp Publication
- Description: Record a succeeded, verified publication stage on the catalog McpServer.
- Parameters: `entity_id` (path, required)
- Request body: application/json: `McpPublicationRecordBody` (required)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### POST `/catalog/mcp-servers/{entity_id}/publish`

**Deprecated**

- Operation id: `publish_mcp_server_catalog_mcp_servers__entity_id__publish_post`
- Summary: Publish Mcp Server
- Description: Draft the next publish stage (``publish``, or ``deny`` then ``change``).
- Parameters: `entity_id` (path, required)
- Request body: application/json: `McpPublishBody` (required)
- Responses: `201` `McpPublicationDraft`; `422` `HTTPValidationError`

#### POST `/catalog/mcp-servers/{entity_id}/unpublish`

**Deprecated**

- Operation id: `unpublish_mcp_server_catalog_mcp_servers__entity_id__unpublish_post`
- Summary: Unpublish Mcp Server
- Description: Draft the next unpublish stage (``deny``, then ``remove``).
- Parameters: `entity_id` (path, required)
- Request body: application/json: `McpUnpublishBody` (required)
- Responses: `201` `McpPublicationDraft`; `422` `HTTPValidationError`

#### GET `/catalog/recertifications`

**Deprecated**

- Operation id: `recertifications_catalog_recertifications_get`
- Summary: Recertifications
- Parameters: `within_days` (query), `include` (query), `page_size` (query), `cursor` (query)
- Responses: `200` `RecertificationPage`; `422` `HTTPValidationError`

#### POST `/catalog/reconcile/stale-agents/confirm`

**Deprecated**

- Operation id: `stale_confirm_catalog_reconcile_stale_agents_confirm_post`
- Summary: Stale Confirm
- Request body: application/json: `StaleAgentConfirm` (required)
- Responses: `200` `StaleAgentOutcome`; `422` `HTTPValidationError`

#### POST `/catalog/reconcile/stale-agents/dry-run`

**Deprecated**

- Operation id: `stale_dry_run_catalog_reconcile_stale_agents_dry_run_post`
- Summary: Stale Dry Run
- Request body: application/json: `StaleAgentRequest` (required)
- Responses: `200` `StaleAgentPlan`; `422` `HTTPValidationError`

#### POST `/catalog/search`

**Deprecated**

- Operation id: `search_catalog_search_post`
- Summary: Search
- Request body: application/json: `GraphSearchRequest` (required)
- Responses: `200` `GraphResult`; `422` `HTTPValidationError`

#### GET `/catalog/undeclared-agents`

**Deprecated**

- Operation id: `undeclared_agents_catalog_undeclared_agents_get`
- Summary: Telemetry-discovered agents awaiting registration
- Description: Draft agents the telemetry projection created that no steward has registered, with first and last seen taken from their edges. Registered (active), deprecated and non-telemetry drafts are absent. Candidates still in quarantine are not listed. Reads are bounded: `truncated` is true when the entity scan, the row cap or any edge scan hit its bound, so the list is partial. Scope comes only from the caller's identity; domain_id narrows within it.
- Parameters: `domain_id` (query)
- Responses: `200` `UndeclaredAgentsResponse`; `422` `HTTPValidationError`

#### GET `/catalog/versions`

**Deprecated**

- Operation id: `list_versions_catalog_versions_get`
- Summary: Revisions of a catalog entity
- Description: Stored revisions of one entity, newest first, bounded and paged (limit 1 to 100). Each item wraps the immutable EntityRevision with `reconstructed`: true marks the single current-state revision synthesized for an entity written before revisions existed (never stored, no earlier version is invented). `gaps` lists entity versions with no stored revision, for example after a failed revision write. An entity outside the caller's scope is 404, the same answer as a missing one.
- Parameters: `entity_id` (query, required), `limit` (query), `cursor` (query)
- Responses: `200` `RevisionListResponse`; `422` `HTTPValidationError`

#### GET `/catalog/versions/diff`

**Deprecated**

- Operation id: `diff_versions_catalog_versions_diff_get`
- Summary: Diff between two revisions of a catalog entity
- Description: Field-level changes between two stored revisions of one entity (from < to), with added and removed capabilities and tags called out. Data scopes are reads/writes edges, not entity fields, so they are not part of the diff. A missing revision is 404 `revision_not_found`; from >= to is 422 `revision_range_invalid`.
- Parameters: `entity_id` (query, required), `from` (query, required), `to` (query, required)
- Responses: `200` `EntityRevisionDiff`; `422` `HTTPValidationError`

### Tag: catalog-approvals

#### GET `/api/v1/catalog/approvals/domains/{domain}/agent-versions/{entity_id}`

- Operation id: `status_api_v1_catalog_approvals_domains__domain__agent_versions__entity_id__get`
- Summary: Status
- Parameters: `domain` (path, required), `entity_id` (path, required)
- Responses: `200` `ApprovalStatus`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/approvals/domains/{domain}/agent-versions/{entity_id}/submit`

- Operation id: `submit_api_v1_catalog_approvals_domains__domain__agent_versions__entity_id__submit_post`
- Summary: Submit
- Parameters: `domain` (path, required), `entity_id` (path, required)
- Request body: application/json: `SubmitBody` (required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/approvals/domains/{domain}/agent-versions/{entity_id}/suspend`

- Operation id: `suspend_api_v1_catalog_approvals_domains__domain__agent_versions__entity_id__suspend_post`
- Summary: Suspend
- Parameters: `domain` (path, required), `entity_id` (path, required)
- Request body: application/json: `SuspendBody` (required)
- Responses: `200` `ActionView`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/approvals/domains/{domain}/pending`

- Operation id: `pending_api_v1_catalog_approvals_domains__domain__pending_get`
- Summary: Pending
- Parameters: `domain` (path, required), `cursor` (query), `limit` (query)
- Responses: `200` `PendingApprovals`; `422` `HTTPValidationError`

### Tag: catalog-curation

#### GET `/api/v1/catalog/curation/edges/{edge_id}`

- Operation id: `presented_api_v1_catalog_curation_edges__edge_id__get`
- Summary: Presented
- Parameters: `edge_id` (path, required)
- Responses: `200` `PresentedEdge`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/curation/edges/{edge_id}/decisions`

- Operation id: `decide_api_v1_catalog_curation_edges__edge_id__decisions_post`
- Summary: Decide
- Parameters: `edge_id` (path, required)
- Request body: application/json: `EdgeOverride-Input` (required)
- Responses: `201` `DecisionResult`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/curation/edges/{edge_id}/observations`

- Operation id: `observations_api_v1_catalog_curation_edges__edge_id__observations_get`
- Summary: Observations
- Parameters: `edge_id` (path, required), `page_size` (query), `cursor` (query)
- Responses: `200` `Page_EdgeObservation_`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/curation/edges/{edge_id}/overrides`

- Operation id: `overrides_api_v1_catalog_curation_edges__edge_id__overrides_get`
- Summary: Overrides
- Parameters: `edge_id` (path, required)
- Responses: `200` `OverrideHistory`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/curation/review-queue`

- Operation id: `review_queue_api_v1_catalog_curation_review_queue_get`
- Summary: Review Queue
- Description: Open conflicts in the caller's scope, oldest first, in domains they may curate.
- Parameters: `limit` (query)
- Responses: `200` `ReviewQueuePage`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/curation/review-queue/{item_id}/resolve`

- Operation id: `resolve_review_item_api_v1_catalog_curation_review_queue__item_id__resolve_post`
- Summary: Resolve Review Item
- Parameters: `item_id` (path, required)
- Request body: application/json: `ReviewResolveBody` (required)
- Responses: `200` `ReviewItem`; `422` `HTTPValidationError`

#### GET `/catalog/curation/edges/{edge_id}`

**Deprecated**

- Operation id: `presented_catalog_curation_edges__edge_id__get`
- Summary: Presented
- Parameters: `edge_id` (path, required)
- Responses: `200` `PresentedEdge`; `422` `HTTPValidationError`

#### POST `/catalog/curation/edges/{edge_id}/decisions`

**Deprecated**

- Operation id: `decide_catalog_curation_edges__edge_id__decisions_post`
- Summary: Decide
- Parameters: `edge_id` (path, required)
- Request body: application/json: `EdgeOverride-Input` (required)
- Responses: `201` `DecisionResult`; `422` `HTTPValidationError`

#### GET `/catalog/curation/edges/{edge_id}/observations`

**Deprecated**

- Operation id: `observations_catalog_curation_edges__edge_id__observations_get`
- Summary: Observations
- Parameters: `edge_id` (path, required), `page_size` (query), `cursor` (query)
- Responses: `200` `Page_EdgeObservation_`; `422` `HTTPValidationError`

#### GET `/catalog/curation/edges/{edge_id}/overrides`

**Deprecated**

- Operation id: `overrides_catalog_curation_edges__edge_id__overrides_get`
- Summary: Overrides
- Parameters: `edge_id` (path, required)
- Responses: `200` `OverrideHistory`; `422` `HTTPValidationError`

#### GET `/catalog/curation/review-queue`

**Deprecated**

- Operation id: `review_queue_catalog_curation_review_queue_get`
- Summary: Review Queue
- Description: Open conflicts in the caller's scope, oldest first, in domains they may curate.
- Parameters: `limit` (query)
- Responses: `200` `ReviewQueuePage`; `422` `HTTPValidationError`

#### POST `/catalog/curation/review-queue/{item_id}/resolve`

**Deprecated**

- Operation id: `resolve_review_item_catalog_curation_review_queue__item_id__resolve_post`
- Summary: Resolve Review Item
- Parameters: `item_id` (path, required)
- Request body: application/json: `ReviewResolveBody` (required)
- Responses: `200` `ReviewItem`; `422` `HTTPValidationError`

### Tag: compliance

#### GET `/api/v1/compliance/domains/{domain}/bundle`

- Operation id: `get_bundle_api_v1_compliance_domains__domain__bundle_get`
- Summary: Get Bundle
- Parameters: `domain` (path, required), `framework_id` (query, required), `window_days` (query)
- Responses: `200` `EvidenceBundle`; `422` `HTTPValidationError`

#### GET `/api/v1/compliance/domains/{domain}/bundle/export`

- Operation id: `export_bundle_api_v1_compliance_domains__domain__bundle_export_get`
- Summary: Export Bundle
- Parameters: `domain` (path, required), `framework_id` (query, required), `format` (query), `window_days` (query)
- Responses: `200` no body; `422` `HTTPValidationError`

#### GET `/api/v1/compliance/frameworks`

- Operation id: `list_frameworks_api_v1_compliance_frameworks_get`
- Summary: List Frameworks
- Responses: `200` `FrameworkListResponse`

#### GET `/api/v1/compliance/frameworks/{framework_id}`

- Operation id: `get_framework_api_v1_compliance_frameworks__framework_id__get`
- Summary: Get Framework
- Parameters: `framework_id` (path, required)
- Responses: `200` `FrameworkDetailResponse`; `422` `HTTPValidationError`

### Tag: copilot

#### GET `/api/v1/copilot/conversations`

- Operation id: `list_conversations_api_v1_copilot_conversations_get`
- Summary: List Conversations
- Parameters: `cursor` (query), `limit` (query)
- Responses: `200` `ConversationList`; `422` `HTTPValidationError`

#### POST `/api/v1/copilot/conversations`

- Operation id: `create_conversation_api_v1_copilot_conversations_post`
- Summary: Create Conversation
- Responses: `201` `ConversationCreated`

#### GET `/api/v1/copilot/conversations/{conversation_id}`

- Operation id: `get_conversation_api_v1_copilot_conversations__conversation_id__get`
- Summary: Get Conversation
- Parameters: `conversation_id` (path, required)
- Responses: `200` `ConversationView`; `422` `HTTPValidationError`

#### DELETE `/api/v1/copilot/conversations/{conversation_id}`

- Operation id: `delete_conversation_api_v1_copilot_conversations__conversation_id__delete`
- Summary: Delete Conversation
- Parameters: `conversation_id` (path, required)
- Responses: `204` no body; `422` `HTTPValidationError`

#### POST `/api/v1/copilot/conversations/{conversation_id}/messages`

- Operation id: `post_message_api_v1_copilot_conversations__conversation_id__messages_post`
- Summary: Post Message
- Parameters: `conversation_id` (path, required)
- Request body: application/json: `MessageBody` (required)
- Responses: `200` no body; `422` `HTTPValidationError`

#### GET `/api/v1/copilot/status`

- Operation id: `copilot_status_api_v1_copilot_status_get`
- Summary: Copilot Status
- Responses: `200` `CopilotStatus`

### Tag: dashboards

#### GET `/api/v1/dashboards/domains/{domain}/{metric}`

- Operation id: `get_dashboard_api_v1_dashboards_domains__domain___metric__get`
- Summary: Get Dashboard
- Parameters: `domain` (path, required), `metric` (path, required), `days` (query), `grain` (query), `max_series` (query), `max_points` (query)
- Responses: `200` `DashboardResponse`; `422` `HTTPValidationError`

### Tag: deploy

#### POST `/api/v1/deploy/apply/domains/{domain}/plans/apply`

- Operation id: `apply_plan_api_v1_deploy_apply_domains__domain__plans_apply_post`
- Summary: Apply Plan
- Parameters: `domain` (path, required)
- Request body: application/json: `ApplyBody` (required)
- Responses: `201` `ApplyView`; `422` `HTTPValidationError`

#### POST `/api/v1/deploy/apply/domains/{domain}/plans/approve`

- Operation id: `approve_plan_api_v1_deploy_apply_domains__domain__plans_approve_post`
- Summary: Approve Plan
- Parameters: `domain` (path, required)
- Request body: application/json: `ApprovePlanBody` (required)
- Responses: `201` `ApprovedPlanView`; `422` `HTTPValidationError`

#### POST `/api/v1/deploy/apply/domains/{domain}/uninstall/preview`

**Preview/unverified**

- Operation id: `preview_uninstall_api_v1_deploy_apply_domains__domain__uninstall_preview_post`
- Summary: Preview Uninstall
- Parameters: `domain` (path, required)
- Request body: application/json: `UninstallPreviewBody` (required)
- Responses: `201` `UninstallPreviewView`; `422` `HTTPValidationError`

#### POST `/api/v1/deploy/plan`

- Operation id: `plan_api_v1_deploy_plan_post`
- Summary: Plan
- Request body: application/json: `PlanRequest` (required)
- Responses: `200` `PlanResponse`; `422` `HTTPValidationError`

#### POST `/api/v1/deploy/scan`

- Operation id: `scan_api_v1_deploy_scan_post`
- Summary: Scan
- Request body: application/json: `ScanRequest` (required)
- Responses: `200` `ScanResponse`; `422` `HTTPValidationError`

#### POST `/v1/deploy/plan`

**Deprecated**

- Operation id: `plan_v1_deploy_plan_post`
- Summary: Plan
- Request body: application/json: `PlanRequest` (required)
- Responses: `200` `PlanResponse`; `422` `HTTPValidationError`

#### POST `/v1/deploy/scan`

**Deprecated**

- Operation id: `scan_v1_deploy_scan_post`
- Summary: Scan
- Request body: application/json: `ScanRequest` (required)
- Responses: `200` `ScanResponse`; `422` `HTTPValidationError`

### Tag: evaluation

#### GET `/api/v1/evaluation/domains/{domain}/calibration-samples`

- Operation id: `calibration_sample_api_v1_evaluation_domains__domain__calibration_samples_get`
- Summary: Calibration Sample
- Parameters: `domain` (path, required), `subject_ref` (query, required)
- Responses: `200` `CalibrationSampleOut`; `422` `HTTPValidationError`

#### GET `/api/v1/evaluation/domains/{domain}/quality`

- Operation id: `quality_api_v1_evaluation_domains__domain__quality_get`
- Summary: Quality
- Parameters: `domain` (path, required), `subject_id` (query)
- Responses: `200` `QualityResponse`; `422` `HTTPValidationError`

#### GET `/api/v1/evaluation/domains/{domain}/results`

- Operation id: `list_results_api_v1_evaluation_domains__domain__results_get`
- Summary: List Results
- Parameters: `domain` (path, required), `subject_id` (query), `dimension` (query), `cursor` (query), `limit` (query)
- Responses: `200` `ResultsList`; `422` `HTTPValidationError`

#### GET `/api/v1/evaluation/safety/domains/{domain}/subjects/{subject_id}/records`

- Operation id: `list_records_api_v1_evaluation_safety_domains__domain__subjects__subject_id__records_get`
- Summary: List Records
- Parameters: `domain` (path, required), `subject_id` (path, required), `limit` (query)
- Responses: `200` `RecordList`; `422` `HTTPValidationError`

#### POST `/api/v1/evaluation/safety/domains/{domain}/subjects/{subject_id}/records`

- Operation id: `record_api_v1_evaluation_safety_domains__domain__subjects__subject_id__records_post`
- Summary: Record
- Parameters: `domain` (path, required), `subject_id` (path, required)
- Request body: application/json: `RecordBody` (required)
- Responses: `201` `SafetyEvaluationRecord`; `422` `HTTPValidationError`

#### POST `/api/v1/evaluation/safety/domains/{domain}/subjects/{subject_id}/records/from-evaluation/{evaluation_id}`

- Operation id: `record_from_evaluation_api_v1_evaluation_safety_domains__domain__subjects__subject_id__records_from_evaluation__evaluation_id__post`
- Summary: Record From Evaluation
- Parameters: `domain` (path, required), `subject_id` (path, required), `evaluation_id` (path, required)
- Responses: `201` `SafetyEvaluationRecord`; `422` `HTTPValidationError`

### Tag: federation

#### GET `/api/v1/federation/cell-summary`

- Operation id: `cell_summary_api_v1_federation_cell_summary_get`
- Summary: Cell Summary
- Parameters: `days` (query)
- Responses: `200` `CellSummary`; `422` `HTTPValidationError`

#### GET `/api/v1/federation/summary`

- Operation id: `merged_summary_api_v1_federation_summary_get`
- Summary: Merged Summary
- Parameters: `days` (query), `cells` (query)
- Responses: `200` `MergedSummary`; `422` `HTTPValidationError`

### Tag: finops

#### GET `/api/v1/finops/domains/{domain}/forecast`

- Operation id: `get_forecast_api_v1_finops_domains__domain__forecast_get`
- Summary: Get Forecast
- Parameters: `domain` (path, required), `history_days` (query), `horizon_days` (query), `currency` (query), `as_of` (query)
- Responses: `200` `ForecastResponse`; `422` `HTTPValidationError`

### Tag: finops-budgets

#### GET `/api/v1/finops/budgets`

- Operation id: `list_budget_statuses_api_v1_finops_budgets_get`
- Summary: List Budget Statuses
- Parameters: `limit` (query), `cursor` (query)
- Responses: `200` `BudgetStatusPage`; `422` `HTTPValidationError`

#### POST `/api/v1/finops/budgets/{budget_id}/cutoff-proposal`

- Operation id: `propose_cutoff_api_v1_finops_budgets__budget_id__cutoff_proposal_post`
- Summary: Propose Cutoff
- Parameters: `budget_id` (path, required)
- Request body: application/json: `CutoffProposalBody` (required)
- Responses: `201` `ActionView`; `422` `HTTPValidationError`

#### GET `/api/v1/finops/budgets/{budget_id}/status`

- Operation id: `get_budget_status_api_v1_finops_budgets__budget_id__status_get`
- Summary: Get Budget Status
- Parameters: `budget_id` (path, required)
- Responses: `200` `BudgetStatusView`; `422` `HTTPValidationError`

### Tag: finops-chargeback

#### GET `/api/v1/finops/chargeback/domains/{domain}/cost-centers`

- Operation id: `cost_centers_api_v1_finops_chargeback_domains__domain__cost_centers_get`
- Summary: Cost Centers
- Parameters: `domain` (path, required), `from` (query), `to` (query), `currency` (query), `mode` (query)
- Responses: `200` `ChargebackResponse`; `422` `HTTPValidationError`

#### GET `/api/v1/finops/chargeback/domains/{domain}/cost-centers/export`

- Operation id: `export_cost_centers_api_v1_finops_chargeback_domains__domain__cost_centers_export_get`
- Summary: Export Cost Centers
- Parameters: `domain` (path, required), `from` (query), `to` (query), `currency` (query), `mode` (query), `format` (query)
- Responses: `200` no body; `422` `HTTPValidationError`

### Tag: gateways

#### GET `/api/v1/gateways/domains/{domain}/gateways`

- Operation id: `list_gateways_api_v1_gateways_domains__domain__gateways_get`
- Summary: List Gateways
- Parameters: `domain` (path, required), `cursor` (query), `limit` (query)
- Responses: `200` `GatewayList`; `422` `HTTPValidationError`

#### POST `/api/v1/gateways/domains/{domain}/gateways`

- Operation id: `register_gateway_api_v1_gateways_domains__domain__gateways_post`
- Summary: Register Gateway
- Parameters: `domain` (path, required)
- Request body: application/json: `RegisterGatewayBody` (required)
- Responses: `201` `GatewayRegistration`; `422` `HTTPValidationError`

#### GET `/api/v1/gateways/domains/{domain}/gateways/{gateway_id}`

- Operation id: `get_gateway_api_v1_gateways_domains__domain__gateways__gateway_id__get`
- Summary: Get Gateway
- Parameters: `domain` (path, required), `gateway_id` (path, required)
- Responses: `200` `GatewayDetail`; `422` `HTTPValidationError`

#### GET `/api/v1/gateways/domains/{domain}/gateways/{gateway_id}/inventory`

- Operation id: `get_inventory_api_v1_gateways_domains__domain__gateways__gateway_id__inventory_get`
- Summary: Get Inventory
- Parameters: `domain` (path, required), `gateway_id` (path, required)
- Responses: `200` `GatewayInventory`; `422` `HTTPValidationError`

#### POST `/api/v1/gateways/domains/{domain}/gateways/{gateway_id}/mode`

- Operation id: `change_gateway_mode_api_v1_gateways_domains__domain__gateways__gateway_id__mode_post`
- Summary: Change Gateway Mode
- Description: Draft the audited ``gateway_mode_change`` intent (the switch runs in the executor).
- Parameters: `domain` (path, required), `gateway_id` (path, required)
- Request body: application/json: `GatewayModeBody` (required)
- Responses: `201` `ActionView`; `422` `HTTPValidationError`

#### POST `/api/v1/gateways/domains/{domain}/gateways/{gateway_id}/sync`

- Operation id: `sync_gateway_api_v1_gateways_domains__domain__gateways__gateway_id__sync_post`
- Summary: Sync Gateway
- Parameters: `domain` (path, required), `gateway_id` (path, required)
- Responses: `200` `GatewayDetail`; `422` `HTTPValidationError`

### Tag: governance-checks

#### POST `/api/v1/governance/checks/registration`

- Operation id: `registration_check_api_v1_governance_checks_registration_post`
- Summary: Registration Check
- Description: Ask whether an agent version is registered, approved, free of open policy violations, risk-assessed and safety-evaluated. Body: a `RegistrationCheckRequest` (at most 4096 bytes). The answer reports recorded state at `decided_at`: a pass is not an approval, and the check blocks nothing by itself (the pipeline decides). Needs `registration.check`.
- Responses: `200` `RegistrationCheckResponse`

### Tag: governance-decide

#### POST `/api/v1/governance/decide`

- Operation id: `decide_api_v1_governance_decide_post`
- Summary: Decide
- Description: Ask whether a model call, tool use or data access matches a published policy at the `sdk` point. Body: a `PolicyDecisionRequest` naming one of the producer's agents.
- Responses: `200` `PolicyDecisionResponse`

#### GET `/api/v1/governance/decide/status`

- Operation id: `decide_status_api_v1_governance_decide_status_get`
- Summary: Decide Status
- Description: Per-producer decision counters of the caller's customer (this API replica).
- Responses: `200` `DecideStatusView`

### Tag: governance-enforcement

#### GET `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings`

- Operation id: `list_enforcement_bindings_api_v1_governance_enforcement_gateway_domains__domain__bindings_get`
- Summary: List Enforcement Bindings
- Parameters: `domain` (path, required), `policy_id` (query), `point` (query)
- Responses: `200` `EnforcementBindingList`; `422` `HTTPValidationError`

#### GET `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings/{binding_id}`

- Operation id: `get_enforcement_binding_api_v1_governance_enforcement_gateway_domains__domain__bindings__binding_id__get`
- Summary: Get Enforcement Binding
- Parameters: `domain` (path, required), `binding_id` (path, required)
- Responses: `200` `EnforcementBindingView`; `422` `HTTPValidationError`

#### POST `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings/{binding_id}/apply`

- Operation id: `draft_gateway_apply_api_v1_governance_enforcement_gateway_domains__domain__bindings__binding_id__apply_post`
- Summary: Draft Gateway Apply
- Parameters: `domain` (path, required), `binding_id` (path, required)
- Request body: application/json: `BindingApplyBody` (required)
- Responses: `201` `ActionView`; `422` `HTTPValidationError`

#### POST `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings/{binding_id}/check`

- Operation id: `check_gateway_binding_api_v1_governance_enforcement_gateway_domains__domain__bindings__binding_id__check_post`
- Summary: Check Gateway Binding
- Parameters: `domain` (path, required), `binding_id` (path, required)
- Request body: application/json: `BindingCheckBody` (required)
- Responses: `200` `BindingCheckView`; `422` `HTTPValidationError`

#### POST `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings/{binding_id}/record`

- Operation id: `record_gateway_apply_api_v1_governance_enforcement_gateway_domains__domain__bindings__binding_id__record_post`
- Summary: Record Gateway Apply
- Parameters: `domain` (path, required), `binding_id` (path, required)
- Request body: application/json: `BindingRecordBody` (required)
- Responses: `200` `EnforcementBindingView`; `422` `HTTPValidationError`

#### POST `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings/{binding_id}/remove`

- Operation id: `draft_gateway_remove_api_v1_governance_enforcement_gateway_domains__domain__bindings__binding_id__remove_post`
- Summary: Draft Gateway Remove
- Parameters: `domain` (path, required), `binding_id` (path, required)
- Request body: application/json: `BindingRemoveBody` (required)
- Responses: `201` `ActionView`; `422` `HTTPValidationError`

#### GET `/api/v1/governance/enforcement/tools/domains/{domain}/bindings`

- Operation id: `list_tool_guard_bindings_api_v1_governance_enforcement_tools_domains__domain__bindings_get`
- Summary: List Tool Guard Bindings
- Parameters: `domain` (path, required)
- Responses: `200` `ToolBindingList`; `422` `HTTPValidationError`

#### GET `/api/v1/governance/enforcement/tools/domains/{domain}/decisions/summary`

- Operation id: `get_tool_guard_decision_summary_api_v1_governance_enforcement_tools_domains__domain__decisions_summary_get`
- Summary: Get Tool Guard Decision Summary
- Parameters: `domain` (path, required)
- Responses: `200` `ToolDecisionSummary`; `422` `HTTPValidationError`

### Tag: governance-policy

#### GET `/api/v1/governance/policy/domains/{domain}/bindings`

- Operation id: `list_bindings_api_v1_governance_policy_domains__domain__bindings_get`
- Summary: List Bindings
- Parameters: `domain` (path, required), `policy_id` (query), `point` (query)
- Responses: `200` `BindingList`; `422` `HTTPValidationError`

#### GET `/api/v1/governance/policy/domains/{domain}/exceptions`

- Operation id: `list_exceptions_api_v1_governance_policy_domains__domain__exceptions_get`
- Summary: List Exceptions
- Parameters: `domain` (path, required), `status` (query), `policy_id` (query), `violation_id` (query), `cursor` (query), `limit` (query)
- Responses: `200` `ExceptionList`; `422` `HTTPValidationError`

#### GET `/api/v1/governance/policy/domains/{domain}/policies`

- Operation id: `list_policies_api_v1_governance_policy_domains__domain__policies_get`
- Summary: List Policies
- Parameters: `domain` (path, required), `cursor` (query), `limit` (query)
- Responses: `200` `PolicyList`; `422` `HTTPValidationError`

#### POST `/api/v1/governance/policy/domains/{domain}/policies`

- Operation id: `create_policy_draft_api_v1_governance_policy_domains__domain__policies_post`
- Summary: Create Policy Draft
- Parameters: `domain` (path, required)
- Request body: application/json: `PolicyCreateBody` (required)
- Responses: `201` `PolicyView`; `422` `HTTPValidationError`

#### GET `/api/v1/governance/policy/domains/{domain}/policies/{policy_id}`

- Operation id: `get_policy_api_v1_governance_policy_domains__domain__policies__policy_id__get`
- Summary: Get Policy
- Parameters: `domain` (path, required), `policy_id` (path, required), `version` (query)
- Responses: `200` `PolicyView`; `422` `HTTPValidationError`

#### PUT `/api/v1/governance/policy/domains/{domain}/policies/{policy_id}/draft`

- Operation id: `replace_policy_draft_api_v1_governance_policy_domains__domain__policies__policy_id__draft_put`
- Summary: Replace Policy Draft
- Parameters: `domain` (path, required), `policy_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `PolicyDraftBody` (required)
- Responses: `200` `PolicyView`; `422` `HTTPValidationError`

#### POST `/api/v1/governance/policy/domains/{domain}/policies/{policy_id}/publish`

- Operation id: `draft_policy_publish_api_v1_governance_policy_domains__domain__policies__policy_id__publish_post`
- Summary: Draft Policy Publish
- Parameters: `domain` (path, required), `policy_id` (path, required)
- Request body: application/json: `PolicyStageBody` (required)
- Responses: `201` `ActionView`; `422` `HTTPValidationError`

#### POST `/api/v1/governance/policy/domains/{domain}/policies/{policy_id}/retire`

- Operation id: `draft_policy_retire_api_v1_governance_policy_domains__domain__policies__policy_id__retire_post`
- Summary: Draft Policy Retire
- Parameters: `domain` (path, required), `policy_id` (path, required)
- Request body: application/json: `PolicyStageBody` (required)
- Responses: `201` `ActionView`; `422` `HTTPValidationError`

#### GET `/api/v1/governance/policy/domains/{domain}/policies/{policy_id}/versions`

- Operation id: `list_policy_versions_api_v1_governance_policy_domains__domain__policies__policy_id__versions_get`
- Summary: List Policy Versions
- Parameters: `domain` (path, required), `policy_id` (path, required)
- Responses: `200` `VersionList`; `422` `HTTPValidationError`

#### GET `/api/v1/governance/policy/domains/{domain}/violations`

- Operation id: `list_violations_api_v1_governance_policy_domains__domain__violations_get`
- Summary: List Violations
- Parameters: `domain` (path, required), `status` (query), `policy_id` (query), `rule_id` (query), `severity` (query), `cursor` (query), `limit` (query)
- Responses: `200` `ViolationList`; `422` `HTTPValidationError`

#### GET `/api/v1/governance/policy/domains/{domain}/violations/{violation_id}`

- Operation id: `get_violation_api_v1_governance_policy_domains__domain__violations__violation_id__get`
- Summary: Get Violation
- Parameters: `domain` (path, required), `violation_id` (path, required)
- Responses: `200` `ViolationView`; `422` `HTTPValidationError`

#### POST `/api/v1/governance/policy/domains/{domain}/violations/{violation_id}/exception-requests`

- Operation id: `request_policy_exception_api_v1_governance_policy_domains__domain__violations__violation_id__exception_requests_post`
- Summary: Request Policy Exception
- Parameters: `domain` (path, required), `violation_id` (path, required)
- Request body: application/json: `ExceptionRequestBody` (required)
- Responses: `201` `ExceptionRequestView`; `422` `HTTPValidationError`

#### GET `/api/v1/governance/policy/status`

- Operation id: `governance_policy_status_api_v1_governance_policy_status_get`
- Summary: Governance Policy Status
- Responses: `200` `GovernanceStatusView`

### Tag: governance-trail

#### GET `/api/v1/governance/trail`

- Operation id: `read_governance_trail_api_v1_governance_trail_get`
- Summary: Read Governance Trail
- Parameters: `violation_id` (query, required)
- Responses: `200` `GovernanceTrail`; `422` `HTTPValidationError`

### Tag: health

#### GET `/healthz`

- Operation id: `healthz_healthz_get`
- Summary: Healthz
- Responses: `200` `HealthzResponse`

#### GET `/readyz`

- Operation id: `readyz_readyz_get`
- Summary: Readyz
- Responses: `200` `ReadyzResponse`; `503` `ReadyzResponse`

### Tag: incidents

#### GET `/api/v1/incidents`

- Operation id: `list_incidents_api_v1_incidents_get`
- Summary: List Incidents
- Parameters: `status` (query), `severity` (query), `source` (query), `domain` (query), `entity_id` (query), `limit` (query)
- Responses: `200` `IncidentList`; `422` `HTTPValidationError`

#### GET `/api/v1/incidents/{incident_id}`

- Operation id: `get_incident_api_v1_incidents__incident_id__get`
- Summary: Get Incident
- Parameters: `incident_id` (path, required)
- Responses: `200` `IncidentDetailView`; `422` `HTTPValidationError`

#### POST `/api/v1/incidents/{incident_id}/acknowledge`

- Operation id: `acknowledge_incident_api_v1_incidents__incident_id__acknowledge_post`
- Summary: Acknowledge Incident
- Parameters: `incident_id` (path, required), `If-Match` (header)
- Responses: `200` `IncidentView`; `422` `HTTPValidationError`

#### POST `/api/v1/incidents/{incident_id}/assign`

- Operation id: `assign_incident_api_v1_incidents__incident_id__assign_post`
- Summary: Assign Incident
- Parameters: `incident_id` (path, required), `If-Match` (header)
- Request body: application/json: `AssignBody` (required)
- Responses: `200` `IncidentView`; `422` `HTTPValidationError`

#### POST `/api/v1/incidents/{incident_id}/comment`

- Operation id: `comment_incident_api_v1_incidents__incident_id__comment_post`
- Summary: Comment Incident
- Parameters: `incident_id` (path, required), `If-Match` (header)
- Request body: application/json: `CommentBody` (required)
- Responses: `200` `IncidentView`; `422` `HTTPValidationError`

#### POST `/api/v1/incidents/{incident_id}/reopen`

- Operation id: `reopen_incident_api_v1_incidents__incident_id__reopen_post`
- Summary: Reopen Incident
- Parameters: `incident_id` (path, required), `If-Match` (header)
- Responses: `200` `IncidentView`; `422` `HTTPValidationError`

#### POST `/api/v1/incidents/{incident_id}/resolve`

- Operation id: `resolve_incident_api_v1_incidents__incident_id__resolve_post`
- Summary: Resolve Incident
- Parameters: `incident_id` (path, required), `If-Match` (header)
- Responses: `200` `IncidentView`; `422` `HTTPValidationError`

#### GET `/api/v1/incidents/{incident_id}/tickets`

- Operation id: `get_incident_tickets_api_v1_incidents__incident_id__tickets_get`
- Summary: Ticket systems, the exact ticket a draft would create, and ticket intents
- Parameters: `incident_id` (path, required), `idempotency_key` (query)
- Responses: `200` `TicketPanelView`; `422` `HTTPValidationError`

#### POST `/api/v1/incidents/{incident_id}/tickets/draft`

- Operation id: `draft_incident_ticket_api_v1_incidents__incident_id__tickets_draft_post`
- Summary: Draft a ticket_create intent for an incident
- Description: Renders the ticket from the stored incident (ids and links only) and drafts a `ticket_create` intent whose diff is that exact ticket. Needs `incident.manage` and `action.propose` on the incident's domain. The intent needs approval by someone other than the requester; undo closes the issue, it never deletes it.
- Parameters: `incident_id` (path, required)
- Request body: application/json: `TicketDraftBody` (required)
- Responses: `200` `TicketDraftView`; `422` `HTTPValidationError`

#### POST `/api/v1/incidents/{incident_id}/tickets/link`

- Operation id: `link_incident_ticket_api_v1_incidents__incident_id__tickets_link_post`
- Summary: Record a verified ticket on the incident
- Parameters: `incident_id` (path, required), `If-Match` (header)
- Request body: application/json: `TicketLinkBody` (required)
- Responses: `200` `IncidentView`; `422` `HTTPValidationError`

### Tag: ingest

#### POST `/api/v1/ingest/capture-scope`

- Operation id: `capture_scope_api_v1_ingest_capture_scope_post`
- Summary: Capture Scope
- Description: Whether content for one of the caller's own sources and a domain would be captured.
- Responses: `200` `CaptureScopeAnswer`

#### POST `/api/v1/ingest/events`

- Operation id: `events_api_v1_ingest_events_post`
- Summary: Events
- Responses: `202` `IngestResult`

#### POST `/api/v1/ingest/interactions`

- Operation id: `interactions_api_v1_ingest_interactions_post`
- Summary: Interactions
- Description: One telemetry CloudEvent with its opt-in content: `{"event": ..., "content": ...}`.
- Responses: `202` `ContentIngestResult`

#### POST `/api/v1/ingest/otlp/metrics`

- Operation id: `metrics_api_v1_ingest_otlp_metrics_post`
- Summary: Metrics
- Responses: `202` `IngestResult`

#### POST `/api/v1/ingest/otlp/traces`

- Operation id: `traces_api_v1_ingest_otlp_traces_post`
- Summary: Traces
- Responses: `202` `IngestResult`

#### POST `/v1/ingest/capture-scope`

**Deprecated**

- Operation id: `capture_scope_v1_ingest_capture_scope_post`
- Summary: Capture Scope
- Description: Whether content for one of the caller's own sources and a domain would be captured.
- Responses: `200` `CaptureScopeAnswer`

#### POST `/v1/ingest/events`

**Deprecated**

- Operation id: `events_v1_ingest_events_post`
- Summary: Events
- Responses: `202` `IngestResult`

#### POST `/v1/ingest/interactions`

**Deprecated**

- Operation id: `interactions_v1_ingest_interactions_post`
- Summary: Interactions
- Description: One telemetry CloudEvent with its opt-in content: `{"event": ..., "content": ...}`.
- Responses: `202` `ContentIngestResult`

#### POST `/v1/ingest/otlp/metrics`

**Deprecated**

- Operation id: `metrics_v1_ingest_otlp_metrics_post`
- Summary: Metrics
- Responses: `202` `IngestResult`

#### POST `/v1/ingest/otlp/traces`

**Deprecated**

- Operation id: `traces_v1_ingest_otlp_traces_post`
- Summary: Traces
- Responses: `202` `IngestResult`

### Tag: interactions

#### POST `/api/v1/domains/{domain_id}/interaction-exports`

- Operation id: `create_interaction_export_api_v1_domains__domain_id__interaction_exports_post`
- Summary: Create Interaction Export
- Parameters: `domain_id` (path, required)
- Request body: application/json: `InteractionExportRequest` (required)
- Responses: `201` `InteractionExportManifest`; `422` `HTTPValidationError`

#### GET `/api/v1/domains/{domain_id}/interaction-exports/{export_id}`

- Operation id: `get_interaction_export_api_v1_domains__domain_id__interaction_exports__export_id__get`
- Summary: Get Interaction Export
- Parameters: `domain_id` (path, required), `export_id` (path, required)
- Responses: `200` `InteractionExportManifest`; `422` `HTTPValidationError`

#### GET `/api/v1/domains/{domain_id}/interaction-exports/{export_id}/bundle`

- Operation id: `download_interaction_export_api_v1_domains__domain_id__interaction_exports__export_id__bundle_get`
- Summary: Download Interaction Export
- Parameters: `domain_id` (path, required), `export_id` (path, required)
- Responses: `200` no body; `422` `HTTPValidationError`

#### GET `/api/v1/domains/{domain_id}/interactions`

- Operation id: `search_interactions_api_v1_domains__domain_id__interactions_get`
- Summary: Search Interactions
- Parameters: `domain_id` (path, required), `agent_id` (query), `principal_id` (query), `tool_id` (query), `data_asset_id` (query), `detected_category` (query), `from` (query), `to` (query), `page_size` (query), `continuation` (query)
- Responses: `200` `InteractionPage`; `422` `HTTPValidationError`

#### GET `/api/v1/domains/{domain_id}/interactions/{interaction_id}`

- Operation id: `get_interaction_api_v1_domains__domain_id__interactions__interaction_id__get`
- Summary: Get Interaction
- Parameters: `domain_id` (path, required), `interaction_id` (path, required)
- Responses: `200` `InteractionRecord`; `422` `HTTPValidationError`

#### POST `/api/v1/domains/{domain_id}/interactions/{interaction_id}/content-reads`

- Operation id: `read_interaction_content_api_v1_domains__domain_id__interactions__interaction_id__content_reads_post`
- Summary: Read Interaction Content
- Parameters: `domain_id` (path, required), `interaction_id` (path, required)
- Request body: application/json: `InteractionAccessPurpose` (required)
- Responses: `200` `RedactedContent`; `422` `HTTPValidationError`

### Tag: lifecycle

#### GET `/api/v1/lifecycle/holds`

- Operation id: `list_holds_api_v1_lifecycle_holds_get`
- Summary: List Holds
- Responses: `200` array of `HoldView`

#### POST `/api/v1/lifecycle/holds`

- Operation id: `place_hold_api_v1_lifecycle_holds_post`
- Summary: Place Hold
- Request body: application/json: `HoldCreate` (required)
- Responses: `201` `HoldView`; `422` `HTTPValidationError`

#### DELETE `/api/v1/lifecycle/holds/{hold_id}`

- Operation id: `release_hold_api_v1_lifecycle_holds__hold_id__delete`
- Summary: Release Hold
- Parameters: `hold_id` (path, required)
- Responses: `204` no body; `422` `HTTPValidationError`

#### GET `/api/v1/lifecycle/requests`

- Operation id: `list_requests_api_v1_lifecycle_requests_get`
- Summary: List Requests
- Parameters: `limit` (query)
- Responses: `200` array of `RequestView`; `422` `HTTPValidationError`

#### POST `/api/v1/lifecycle/requests`

- Operation id: `submit_request_api_v1_lifecycle_requests_post`
- Summary: Submit Request
- Request body: application/json: `RequestCreate` (required)
- Responses: `202` `RequestAccepted`; `422` `HTTPValidationError`

#### GET `/api/v1/lifecycle/requests/{request_id}`

- Operation id: `get_request_api_v1_lifecycle_requests__request_id__get`
- Summary: Get Request
- Parameters: `request_id` (path, required)
- Responses: `200` `RequestView`; `422` `HTTPValidationError`

#### GET `/api/v1/lifecycle/status`

- Operation id: `status_api_v1_lifecycle_status_get`
- Summary: Status
- Responses: `200` `StatusView`

### Tag: map

#### POST `/api/v1/map/domains/{domain_id}/impact`

- Operation id: `post_impact_api_v1_map_domains__domain_id__impact_post`
- Summary: Post Impact
- Parameters: `domain_id` (path, required)
- Request body: application/json: `ImpactRequest` (required)
- Responses: `200` `ImpactResponse`; `422` `HTTPValidationError`

#### GET `/api/v1/map/domains/{domain_id}/neighborhood/{node_id}`

- Operation id: `get_neighborhood_api_v1_map_domains__domain_id__neighborhood__node_id__get`
- Summary: Get Neighborhood
- Parameters: `domain_id` (path, required), `node_id` (path, required), `node_budget` (query), `edge_budget` (query)
- Responses: `200` `ViewportResponse`; `422` `HTTPValidationError`

#### GET `/api/v1/map/domains/{domain_id}/search`

- Operation id: `search_api_v1_map_domains__domain_id__search_get`
- Summary: Search
- Parameters: `domain_id` (path, required), `q` (query), `limit` (query), `node_type` (query), `tag` (query), `environment` (query), `cloud` (query), `health` (query)
- Responses: `200` `SearchResponse`; `422` `HTTPValidationError`

#### GET `/api/v1/map/domains/{domain_id}/viewport`

- Operation id: `get_viewport_api_v1_map_domains__domain_id__viewport_get`
- Summary: Get Viewport
- Parameters: `domain_id` (path, required), `cluster_id` (query), `cursor` (query), `node_budget` (query), `edge_budget` (query), `node_type` (query), `tag` (query), `environment` (query), `cloud` (query), `health` (query)
- Responses: `200` `ViewportResponse`; `422` `HTTPValidationError`

### Tag: mcp-admin

#### GET `/api/v1/mcp/admin/servers`

- Operation id: `list_servers_api_v1_mcp_admin_servers_get`
- Summary: List Servers
- Parameters: `cursor` (query), `limit` (query)
- Responses: `200` `ServerPage`; `422` `HTTPValidationError`

#### POST `/api/v1/mcp/admin/servers`

- Operation id: `register_server_api_v1_mcp_admin_servers_post`
- Summary: Register Server
- Request body: application/json: `RegisterServerBody` (required)
- Responses: `201` `ServerView`; `422` `HTTPValidationError`

#### GET `/api/v1/mcp/admin/servers/{server_id}`

- Operation id: `get_server_api_v1_mcp_admin_servers__server_id__get`
- Summary: Get Server
- Parameters: `server_id` (path, required)
- Responses: `200` `ServerView`; `422` `HTTPValidationError`

#### PATCH `/api/v1/mcp/admin/servers/{server_id}`

- Operation id: `update_server_api_v1_mcp_admin_servers__server_id__patch`
- Summary: Update Server
- Parameters: `server_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `UpdateServerBody` (required)
- Responses: `200` `ServerView`; `422` `HTTPValidationError`

#### PUT `/api/v1/mcp/admin/servers/{server_id}/private-network`

- Operation id: `set_private_network_api_v1_mcp_admin_servers__server_id__private_network_put`
- Summary: Set Private Network
- Parameters: `server_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `PrivateNetworkBody` (required)
- Responses: `200` `ServerView`; `422` `HTTPValidationError`

#### DELETE `/api/v1/mcp/admin/servers/{server_id}/private-network`

- Operation id: `clear_private_network_api_v1_mcp_admin_servers__server_id__private_network_delete`
- Summary: Clear Private Network
- Parameters: `server_id` (path, required), `If-Match` (header, required)
- Responses: `200` `ServerView`; `422` `HTTPValidationError`

#### POST `/api/v1/mcp/admin/servers/{server_id}/sync`

- Operation id: `sync_server_api_v1_mcp_admin_servers__server_id__sync_post`
- Summary: Sync Server
- Parameters: `server_id` (path, required), `If-Match` (header)
- Responses: `200` `SyncView`; `422` `HTTPValidationError`

#### GET `/api/v1/mcp/admin/servers/{server_id}/tools`

- Operation id: `list_tools_api_v1_mcp_admin_servers__server_id__tools_get`
- Summary: List Tools
- Parameters: `server_id` (path, required)
- Responses: `200` `ToolList`; `422` `HTTPValidationError`

#### POST `/api/v1/mcp/admin/servers/{server_id}/tools/{tool_name}/approval`

- Operation id: `approve_tool_api_v1_mcp_admin_servers__server_id__tools__tool_name__approval_post`
- Summary: Approve Tool
- Parameters: `server_id` (path, required), `tool_name` (path, required), `If-Match` (header, required)
- Request body: application/json: `ApproveToolBody` (required)
- Responses: `200` `ToolList`; `422` `HTTPValidationError`

#### DELETE `/api/v1/mcp/admin/servers/{server_id}/tools/{tool_name}/approval`

- Operation id: `revoke_tool_api_v1_mcp_admin_servers__server_id__tools__tool_name__approval_delete`
- Summary: Revoke Tool
- Parameters: `server_id` (path, required), `tool_name` (path, required), `reason` (query), `If-Match` (header, required)
- Responses: `200` `ToolList`; `422` `HTTPValidationError`

### Tag: me

#### GET `/api/v1/me/access`

- Operation id: `my_access_api_v1_me_access_get`
- Summary: My Access
- Description: The caller's own role assignments and where each came from: `entra_app_role` or `entra_group` (applied from the deployment's Entra claim role mapping, with the mapping entry id) or `policy_store`. Per role: domain count, whether it covers the customer control domain, and its expiry. Any authenticated caller may read it, including one with no role (**200 with an empty `roles` list**). Never returns domain ids, claim values, group object ids, the mapping itself or anything about another principal.
- Responses: `200` `MeAccess`

#### GET `/api/v1/me/domains`

- Operation id: `my_domains_api_v1_me_domains_get`
- Summary: My Domains
- Description: The domains the caller may read (an unexpired role conferring `data.read`, in the caller's own cloud and customer), with display names from the catalog. A caller whose only `data.read` comes from a resource-scoped grant gets **200 with an empty `items` list**: the grant covers one resource, never a domain. A caller holding `data.read` nowhere gets 403.
- Responses: `200` `MeDomains`

### Tag: product-metrics

#### GET `/api/v1/metrics/product/customer`

- Operation id: `customer_metrics_api_v1_metrics_product_customer_get`
- Summary: Customer Metrics
- Responses: `200` `CustomerProductMetrics`

#### GET `/api/v1/metrics/product/domains/{domain}`

- Operation id: `domain_metrics_api_v1_metrics_product_domains__domain__get`
- Summary: Domain Metrics
- Parameters: `domain` (path, required), `days` (query)
- Responses: `200` `DomainProductMetrics`; `422` `HTTPValidationError`

### Tag: recommendations

#### GET `/api/v1/recommendations/domains/{domain}`

- Operation id: `list_recommendations_api_v1_recommendations_domains__domain__get`
- Summary: List Recommendations
- Parameters: `domain` (path, required), `kind` (query), `q` (query), `cursor` (query), `limit` (query)
- Responses: `200` `RecommendationList`; `422` `HTTPValidationError`

#### POST `/api/v1/recommendations/domains/{domain}/executions`

- Operation id: `refuse_execution_api_v1_recommendations_domains__domain__executions_post`
- Summary: Refuse Execution
- Parameters: `domain` (path, required)
- Responses: `409` no body; `422` `HTTPValidationError`

#### GET `/api/v1/recommendations/domains/{domain}/items/{recommendation_id}`

- Operation id: `get_recommendation_api_v1_recommendations_domains__domain__items__recommendation_id__get`
- Summary: Get Recommendation
- Parameters: `domain` (path, required), `recommendation_id` (path, required)
- Responses: `200` `RecommendationDetail`; `422` `HTTPValidationError`

#### POST `/api/v1/recommendations/domains/{domain}/match`

- Operation id: `match_agents_api_v1_recommendations_domains__domain__match_post`
- Summary: Match Agents
- Parameters: `domain` (path, required)
- Request body: application/json: `AgentMatchRequest` (required)
- Responses: `200` `AgentMatchView`; `422` `HTTPValidationError`

#### POST `/api/v1/recommendations/domains/{domain}/match/feedback`

- Operation id: `record_match_feedback_api_v1_recommendations_domains__domain__match_feedback_post`
- Summary: Record Match Feedback
- Parameters: `domain` (path, required)
- Request body: application/json: `AgentMatchFeedbackRequest` (required)
- Responses: `202` `FeedbackAccepted`; `422` `HTTPValidationError`

#### GET `/api/v1/recommendations/domains/{domain}/match/metrics`

- Operation id: `match_metrics_api_v1_recommendations_domains__domain__match_metrics_get`
- Summary: Match Metrics
- Parameters: `domain` (path, required), `since` (query), `until` (query)
- Responses: `200` `MatchMetricsView`; `422` `HTTPValidationError`

#### POST `/api/v1/recommendations/domains/{domain}/review-requests`

- Operation id: `create_review_request_api_v1_recommendations_domains__domain__review_requests_post`
- Summary: Create Review Request
- Parameters: `domain` (path, required)
- Request body: application/json: `ReviewRequestBody` (required)
- Responses: `202` `ReviewRequestCreated`; `422` `HTTPValidationError`

### Tag: reconciliation

#### GET `/api/v1/reconciliation/domains/{domain}`

- Operation id: `reconcile_api_v1_reconciliation_domains__domain__get`
- Summary: Reconcile
- Parameters: `domain` (path, required), `days` (query)
- Responses: `200` `ReconciliationResponse`; `422` `HTTPValidationError`

### Tag: replay

#### GET `/api/v1/replay/domains/{domain_id}/traces`

- Operation id: `list_traces_api_v1_replay_domains__domain_id__traces_get`
- Summary: List Traces
- Parameters: `domain_id` (path, required), `cursor` (query), `page_size` (query)
- Responses: `200` `TracePage`; `422` `HTTPValidationError`

#### GET `/api/v1/replay/domains/{domain_id}/traces/{trace_id}`

- Operation id: `get_trace_api_v1_replay_domains__domain_id__traces__trace_id__get`
- Summary: Get Trace
- Parameters: `domain_id` (path, required), `trace_id` (path, required), `include_payload` (query), `purpose_code` (query), `case_ref` (query)
- Responses: `200` `TraceDetail`; `422` `HTTPValidationError`

### Tag: reports

#### GET `/api/v1/reports/domains/{domain_id}/reports`

- Operation id: `list_reports_api_v1_reports_domains__domain_id__reports_get`
- Summary: List Reports
- Parameters: `domain_id` (path, required), `publication_state` (query), `cursor` (query), `limit` (query)
- Responses: `200` `ReportList`; `422` `HTTPValidationError`

#### POST `/api/v1/reports/domains/{domain_id}/reports`

- Operation id: `create_report_api_v1_reports_domains__domain_id__reports_post`
- Summary: Create Report
- Parameters: `domain_id` (path, required)
- Request body: application/json: `ReportBody` (required)
- Responses: `201` `ReportView`; `422` `HTTPValidationError`

#### GET `/api/v1/reports/domains/{domain_id}/reports/{report_id}`

- Operation id: `get_report_api_v1_reports_domains__domain_id__reports__report_id__get`
- Summary: Get Report
- Parameters: `domain_id` (path, required), `report_id` (path, required)
- Responses: `200` `ReportView`; `422` `HTTPValidationError`

#### PUT `/api/v1/reports/domains/{domain_id}/reports/{report_id}`

- Operation id: `update_report_api_v1_reports_domains__domain_id__reports__report_id__put`
- Summary: Update Report
- Parameters: `domain_id` (path, required), `report_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `ReportBody` (required)
- Responses: `200` `ReportView`; `422` `HTTPValidationError`

#### DELETE `/api/v1/reports/domains/{domain_id}/reports/{report_id}`

- Operation id: `delete_report_api_v1_reports_domains__domain_id__reports__report_id__delete`
- Summary: Delete Report
- Parameters: `domain_id` (path, required), `report_id` (path, required), `If-Match` (header, required)
- Responses: `204` no body; `422` `HTTPValidationError`

#### POST `/api/v1/reports/domains/{domain_id}/reports/{report_id}/publication`

- Operation id: `request_publication_api_v1_reports_domains__domain_id__reports__report_id__publication_post`
- Summary: Request Publication
- Parameters: `domain_id` (path, required), `report_id` (path, required), `If-Match` (header, required)
- Responses: `200` `ReportView`; `422` `HTTPValidationError`

#### POST `/api/v1/reports/domains/{domain_id}/reports/{report_id}/publication/decision`

- Operation id: `decide_publication_api_v1_reports_domains__domain_id__reports__report_id__publication_decision_post`
- Summary: Decide Publication
- Parameters: `domain_id` (path, required), `report_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `neurosphere_api__reports__models__DecisionBody` (required)
- Responses: `200` `ReportView`; `422` `HTTPValidationError`

#### POST `/api/v1/reports/domains/{domain_id}/reports/{report_id}/run`

- Operation id: `run_report_api_v1_reports_domains__domain_id__reports__report_id__run_post`
- Summary: Run Report
- Parameters: `domain_id` (path, required), `report_id` (path, required)
- Responses: `200` `RunView`; `422` `HTTPValidationError`

#### POST `/api/v1/reports/domains/{domain_id}/reports/{report_id}/shares`

- Operation id: `share_report_api_v1_reports_domains__domain_id__reports__report_id__shares_post`
- Summary: Share Report
- Parameters: `domain_id` (path, required), `report_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `ShareBody` (required)
- Responses: `200` `ReportView`; `422` `HTTPValidationError`

#### DELETE `/api/v1/reports/domains/{domain_id}/reports/{report_id}/shares/{principal_id}`

- Operation id: `unshare_report_api_v1_reports_domains__domain_id__reports__report_id__shares__principal_id__delete`
- Summary: Unshare Report
- Parameters: `domain_id` (path, required), `report_id` (path, required), `principal_id` (path, required), `If-Match` (header, required)
- Responses: `200` `ReportView`; `422` `HTTPValidationError`

### Tag: review

#### GET `/api/v1/review/domains/{domain}/items`

- Operation id: `list_items_api_v1_review_domains__domain__items_get`
- Summary: List Items
- Parameters: `domain` (path, required), `kind` (query), `state` (query), `cursor` (query), `limit` (query)
- Responses: `200` `ReviewItemList`; `422` `HTTPValidationError`

#### GET `/api/v1/review/domains/{domain}/items/{item_id}`

- Operation id: `get_item_api_v1_review_domains__domain__items__item_id__get`
- Summary: Get Item
- Parameters: `domain` (path, required), `item_id` (path, required)
- Responses: `200` `ReviewItemView`; `422` `HTTPValidationError`

#### POST `/api/v1/review/domains/{domain}/items/{item_id}/assignment`

- Operation id: `assign_item_api_v1_review_domains__domain__items__item_id__assignment_post`
- Summary: Assign Item
- Parameters: `domain` (path, required), `item_id` (path, required)
- Request body: application/json: `AssignmentBody` (required)
- Responses: `200` `ReviewItemView`; `422` `HTTPValidationError`

#### POST `/api/v1/review/domains/{domain}/items/{item_id}/decisions`

- Operation id: `decide_item_api_v1_review_domains__domain__items__item_id__decisions_post`
- Summary: Decide Item
- Parameters: `domain` (path, required), `item_id` (path, required)
- Request body: application/json: `ReviewDecisionBody` (required)
- Responses: `200` `ReviewItemView`; `422` `HTTPValidationError`

### Tag: risk

#### GET `/api/v1/risk/domains/{domain}/systems`

- Operation id: `list_systems_api_v1_risk_domains__domain__systems_get`
- Summary: List Systems
- Parameters: `domain` (path, required), `limit` (query)
- Responses: `200` `SystemList`; `422` `HTTPValidationError`

#### POST `/api/v1/risk/domains/{domain}/systems`

- Operation id: `create_system_api_v1_risk_domains__domain__systems_post`
- Summary: Create System
- Parameters: `domain` (path, required)
- Request body: application/json: `SystemBody` (required)
- Responses: `201` `SystemView`; `422` `HTTPValidationError`

#### GET `/api/v1/risk/domains/{domain}/systems/{system_id}`

- Operation id: `get_system_api_v1_risk_domains__domain__systems__system_id__get`
- Summary: Get System
- Parameters: `domain` (path, required), `system_id` (path, required)
- Responses: `200` `SystemDetailView`; `422` `HTTPValidationError`

#### PUT `/api/v1/risk/domains/{domain}/systems/{system_id}`

- Operation id: `update_system_api_v1_risk_domains__domain__systems__system_id__put`
- Summary: Update System
- Parameters: `domain` (path, required), `system_id` (path, required), `If-Match` (header)
- Request body: application/json: `SystemUpdateBody` (required)
- Responses: `200` `SystemView`; `422` `HTTPValidationError`

#### GET `/api/v1/risk/domains/{domain}/systems/{system_id}/assessments`

- Operation id: `list_assessments_api_v1_risk_domains__domain__systems__system_id__assessments_get`
- Summary: List Assessments
- Parameters: `domain` (path, required), `system_id` (path, required), `limit` (query)
- Responses: `200` `AssessmentList`; `422` `HTTPValidationError`

#### POST `/api/v1/risk/domains/{domain}/systems/{system_id}/assessments`

- Operation id: `create_assessment_api_v1_risk_domains__domain__systems__system_id__assessments_post`
- Summary: Create Assessment
- Parameters: `domain` (path, required), `system_id` (path, required)
- Request body: application/json: `AssessmentCreateBody` (required)
- Responses: `201` `AssessmentView`; `422` `HTTPValidationError`

#### GET `/api/v1/risk/domains/{domain}/systems/{system_id}/assessments/{assessment_id}/versions/{version}`

- Operation id: `get_assessment_version_api_v1_risk_domains__domain__systems__system_id__assessments__assessment_id__versions__version__get`
- Summary: Get Assessment Version
- Parameters: `domain` (path, required), `system_id` (path, required), `assessment_id` (path, required), `version` (path, required)
- Responses: `200` `AssessmentView`; `422` `HTTPValidationError`

#### PUT `/api/v1/risk/domains/{domain}/systems/{system_id}/assessments/{assessment_id}/versions/{version}`

- Operation id: `save_draft_api_v1_risk_domains__domain__systems__system_id__assessments__assessment_id__versions__version__put`
- Summary: Save Draft
- Parameters: `domain` (path, required), `system_id` (path, required), `assessment_id` (path, required), `version` (path, required), `If-Match` (header)
- Request body: application/json: `AssessmentDraftBody` (required)
- Responses: `200` `AssessmentView`; `422` `HTTPValidationError`

#### POST `/api/v1/risk/domains/{domain}/systems/{system_id}/assessments/{assessment_id}/versions/{version}/submit`

- Operation id: `submit_api_v1_risk_domains__domain__systems__system_id__assessments__assessment_id__versions__version__submit_post`
- Summary: Submit
- Parameters: `domain` (path, required), `system_id` (path, required), `assessment_id` (path, required), `version` (path, required), `If-Match` (header)
- Responses: `200` `SubmitView`; `422` `HTTPValidationError`

#### GET `/api/v1/risk/domains/{domain}/systems/{system_id}/determinations`

- Operation id: `list_determinations_api_v1_risk_domains__domain__systems__system_id__determinations_get`
- Summary: List Determinations
- Parameters: `domain` (path, required), `system_id` (path, required), `limit` (query)
- Responses: `200` `DeterminationList`; `422` `HTTPValidationError`

#### POST `/api/v1/risk/domains/{domain}/systems/{system_id}/determinations`

- Operation id: `record_determination_api_v1_risk_domains__domain__systems__system_id__determinations_post`
- Summary: Record Determination
- Parameters: `domain` (path, required), `system_id` (path, required), `If-Match` (header)
- Request body: application/json: `DeterminationBody` (required)
- Responses: `201` `DeterminationView`; `422` `HTTPValidationError`

#### POST `/api/v1/risk/domains/{domain}/systems/{system_id}/register`

- Operation id: `register_system_api_v1_risk_domains__domain__systems__system_id__register_post`
- Summary: Register System
- Parameters: `domain` (path, required), `system_id` (path, required), `If-Match` (header)
- Responses: `200` `SystemView`; `422` `HTTPValidationError`

#### GET `/api/v1/risk/domains/{domain}/systems/{system_id}/related-controls`

- Operation id: `related_controls_api_v1_risk_domains__domain__systems__system_id__related_controls_get`
- Summary: Related Controls
- Parameters: `domain` (path, required), `system_id` (path, required)
- Responses: `200` `RelatedControlsView`; `422` `HTTPValidationError`

#### POST `/api/v1/risk/domains/{domain}/systems/{system_id}/retire`

- Operation id: `retire_system_api_v1_risk_domains__domain__systems__system_id__retire_post`
- Summary: Retire System
- Parameters: `domain` (path, required), `system_id` (path, required), `If-Match` (header)
- Responses: `200` `SystemView`; `422` `HTTPValidationError`

#### GET `/api/v1/risk/questionnaires/{template_id}`

- Operation id: `get_questionnaire_api_v1_risk_questionnaires__template_id__get`
- Summary: Get Questionnaire
- Parameters: `template_id` (path, required)
- Responses: `200` `QuestionnaireView`; `422` `HTTPValidationError`

### Tag: sandbox

#### GET `/api/v1/sandbox/entities`

- Operation id: `entities_api_v1_sandbox_entities_get`
- Summary: Entities
- Parameters: `kind` (query, required), `limit` (query), `offset` (query)
- Responses: `200` `EntityPage`; `422` `HTTPValidationError`

#### POST `/api/v1/sandbox/reset`

- Operation id: `reset_api_v1_sandbox_reset_post`
- Summary: Reset
- Responses: `200` `ResetResult`

#### GET `/api/v1/sandbox/status`

- Operation id: `status_api_v1_sandbox_status_get`
- Summary: Status
- Responses: `200` `SandboxSummary`

### Tag: sources-status

#### GET `/api/v1/admin/sources/status`

- Operation id: `admin_source_status_api_v1_admin_sources_status_get`
- Summary: Admin Source Status
- Description: The source summary plus a reason code per source and the run status, last attempt time and counts per connector kind. Customer-level `config.manage` only.
- Responses: `200` `SourcesAdminListView`

#### GET `/api/v1/sources/status`

- Operation id: `source_status_api_v1_sources_status_get`
- Summary: Source Status
- Description: The four data sources (Foundry, API Management gateway, billing, Application Insights telemetry) with a state (`not_connected`, `connected_no_data`, `connected`, `failing`) and the last success time. Any caller who can read at least one domain; no reason, count, id, name or host. Application Insights telemetry is always `not_connected` with `available: false`.
- Responses: `200` `SourceStatusListView`

### Tag: ui-adapters

#### GET `/api/v1/audit/domains`

- Operation id: `audit_domains_api_v1_audit_domains_get`
- Summary: Audit Domains
- Responses: `200` `AuditDomainList`

#### GET `/api/v1/audit/domains/{domain}/records`

- Operation id: `audit_domain_records_api_v1_audit_domains__domain__records_get`
- Summary: Audit Domain Records
- Parameters: `domain` (path, required), `cursor` (query), `page_size` (query)
- Responses: `200` `Page_AuditRecord_`; `422` `HTTPValidationError`

#### GET `/api/v1/audit/domains/{domain}/verify`

- Operation id: `audit_domain_verify_api_v1_audit_domains__domain__verify_get`
- Summary: Audit Domain Verify
- Parameters: `domain` (path, required)
- Responses: `200` `ChainVerification`; `422` `HTTPValidationError`

#### GET `/api/v1/capabilities`

- Operation id: `capabilities_api_v1_capabilities_get`
- Summary: Capabilities
- Parameters: `cloud` (query), `region` (query)
- Responses: `200` `CapabilityMatrixView`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/domains/{domain}/curation/edges/{edge_id}`

- Operation id: `read_edge_in_domain_api_v1_catalog_domains__domain__curation_edges__edge_id__get`
- Summary: Read Edge In Domain
- Parameters: `domain` (path, required), `edge_id` (path, required)
- Responses: `200` `CurationEdgeView`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/domains/{domain}/curation/edges/{edge_id}/decisions`

- Operation id: `decide_in_domain_api_v1_catalog_domains__domain__curation_edges__edge_id__decisions_post`
- Summary: Decide In Domain
- Parameters: `domain` (path, required), `edge_id` (path, required)
- Request body: application/json: `CurationDecisionRequest` (required)
- Responses: `201` `DecisionResult`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/domains/{domain}/entities`

- Operation id: `list_domain_entities_api_v1_catalog_domains__domain__entities_get`
- Summary: List Domain Entities
- Parameters: `domain` (path, required), `entity_type` (query), `lifecycle` (query), `page_size` (query), `cursor` (query)
- Responses: `200` `Page_Union_Person__Agent__AgentVersion__ModelDeployment__GroundingSource__Tool__Service__Domain__Owner__Policy__RecommendationReference__RunReference__Grant__McpServer__WorkloadIdentity__`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/domains/{domain}/entities`

- Operation id: `create_entity_in_domain_api_v1_catalog_domains__domain__entities_post`
- Summary: Create Entity In Domain
- Parameters: `domain` (path, required)
- Request body: application/json: `CatalogEntityCreateRequest` (required)
- Responses: `201` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### PUT `/api/v1/catalog/domains/{domain}/entities/{entity_id}`

- Operation id: `update_entity_in_domain_api_v1_catalog_domains__domain__entities__entity_id__put`
- Summary: Update Entity In Domain
- Parameters: `domain` (path, required), `entity_id` (path, required), `If-Match` (header, required)
- Request body: application/json: `CatalogEntityUpdateRequest` (required)
- Responses: `200` `Person` or `Agent` or `AgentVersion` or `ModelDeployment` or `GroundingSource` or `neurosphere_contracts__catalog__v1__tool__Tool` or `Service` or `Domain` or `neurosphere_contracts__catalog__v1__owner__Owner` or `Policy` or `RecommendationReference` or `RunReference` or `Grant` or `McpServer` or `WorkloadIdentity`; `422` `HTTPValidationError`

#### GET `/api/v1/catalog/domains/{domain}/export`

- Operation id: `export_domain_api_v1_catalog_domains__domain__export_get`
- Summary: Export Domain
- Parameters: `domain` (path, required), `entity_type` (query), `lifecycle` (query), `page_size` (query), `cursor` (query)
- Responses: `200` `ExportPage`; `422` `HTTPValidationError`

#### POST `/api/v1/catalog/domains/{domain}/search`

- Operation id: `search_domain_api_v1_catalog_domains__domain__search_post`
- Summary: Search Domain
- Parameters: `domain` (path, required)
- Request body: application/json: `CatalogDomainSearchRequest` (required)
- Responses: `200` `GraphResult`; `422` `HTTPValidationError`

### Tag: workspaces

#### GET `/api/v1/workspaces/{role}`

- Operation id: `workspace_api_v1_workspaces__role__get`
- Summary: Workspace
- Parameters: `role` (path, required)
- Responses: `200` `WorkspaceBody`; `422` `HTTPValidationError`

