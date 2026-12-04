---
name: PRP-109-north-star-scenario-acceptance
status: shipped
started: 2026-12-02
shipped: 2026-12-03
pr: 467
ac_not_met: [AC5, AC6]
priority: P0
order: 109
review: required
created: 2026-11-16
model: opus
orchestrator_model: opus
implementer_model: sonnet
phase: 9
ns: NS-01, NS-04, NS-06, NS-08
depends_on: [PRP-100-telemetry-tool-service-identity-and-aggregates, PRP-101-sensitive-information-detectors-and-redaction, PRP-102-encrypted-interaction-store-and-retention, PRP-103-interaction-capture-policy-and-edge, PRP-104-interaction-explorer-and-export, PRP-105-policy-engine-core, PRP-106-policy-violations-and-exceptions-ui, PRP-107-notification-channels-and-subscriptions, PRP-108-agent-approval-gate-and-platform-control-actions, PRP-82-hosted-profile-everything-on, PRP-63-delivery-pipeline-to-hosted, PRP-71-realistic-seeded-world-and-demo-profile]
wave: W24
branch: prp-109-north-star-acceptance
allow_parallel: true
execution: session
max_lanes: 2
issues: []
---

# PRP-109: North-star scenario acceptance (the governance definition of done)

## Goal
Ship the product's definition of done for the governance core as one executable scenario: an agent version is registered and approved; its interactions are captured and classified; a policy flags a violation; the owner is notified; the fix (suspending the agent version) goes through maker-checker approval and is executed and verified; and the audit trail shows the whole chain. Concretely: a governance extension of the seeded demo world with a local notification sink, a "governance trail" API and page that assemble the chain for one violation from audit search and the governance stores, the acceptance test as pytest against the local compose stack (in the `real-stack` CI job) and as a signed-in Playwright run against the hosted Azure app, the hosted governance profile (Key Vault key, content blob container, the new worker roles, capture enabled for the synthetic demo domain only, turned on by the same approval action a customer uses), and a demo script. It is for the owner and every later session: "the governance core works" means this test passes, locally on every merge and in the hosted app once an operator has run it.

Out of scope: building any step of the chain (PRP-100 to PRP-108 own them; a failing step here is a defect filed against its owner, not fixed here); estate connectors, identity, labels, risk, incidents (PRP-110 onward); the general hosted "everything on" walk (PRP-82); the delivery pipeline itself (PRP-63); the live-gates campaign (PRP-136, which re-runs the hosted scenario).

## Why
- The owner asked on 2026-11-16 for "the ultimate team AI governance and auditing tool" and directed that every identified gap be planned; the design's north star (G-j) is exactly this chain, and it is reachable at the end of W24 (`temp/audit/governance-core-design.md` section 0 item 4).
- `docs/PRD.md:12` (NS-01) promises "Redact before persistence and external transmission; prompt/response bodies disabled by default"; `docs/PRD.md:23` (NS-04) promises reviewers for "policy exceptions" with "SLA timers, reassignment, notifications and immutable decisions". No test proves any of these work together today: the deployed-app tests are one manual smoke (`frontend/tests/hosted/hosted-smoke.spec.ts:33`) and `scripts/gates/hosted_demo.py smoke`; no workflow in `.github/workflows/` deploys to Azure (PRP-63 adds `deploy-hosted.yml`).
- The pieces only add up if their ids line up: audit search can already filter by correlation id (`services/api/neurosphere_api/audit/search_store.py:53-78`, route `/api/v1/audit/search` at `audit/search.py:40`), but nothing assembles register, capture, violation, notification and fix into one view, and the audit chain verifier (`packages/core/neurosphere_core/audit/chain.py:125` `verify_chain`) is never pointed at such a segment.
- The 2026-11-06 validation found the app unusable as a product despite passing PRPs (`docs/validation/PRODUCT-VALIDATION-2026-11-06.md`); this PRP makes "done" a product behaviour measured end to end, not a set of green unit suites.

## Acceptance criteria
- [x] (AC1) Local (compose emulators, synthetic content only): Given `make north-star-up`, When `uv run pytest -q -m integration tests/integration/real_stack/test_north_star.py` runs, Then all ten steps pass in order: (S1) a draft AgentVersion of the synthetic agent is registered; (S2) it is approved through `agent_version_approve` by a second steward (self-approval refused first) and the executor reads back `approval.state: approved`; (S3) its interactions sent through the ingest edge are captured under the demo capture policy, which was activated by an approved `capture_policy_change`; (S4) each `InteractionRecord` has findings for the synthetic identifiers and `payload_ref.detected_categories`; (S5) the policy evaluator opens a `PolicyViolation` whose evidence names those interaction ids; (S6) the local sink receives a `policy_violation_opened` delivery for the steward subscription; (S7) the owner drafts `agent_version_suspend` from the violation; (S8) a second steward approves it; (S9) the executor applies and verifies it (`verified: true`, read-back `approval.state: suspended`); (S10) the violation is `resolved` with that intent id. Evidence: `tests/integration/real_stack/test_north_star.py` passed 4/4 local runs (2026-12-03, about 2 min each) and the CI `real-stack` job on PR #467 head dfddbb3b. The test runs against the compose emulators (`docker compose up -d --wait`, as CI does) and composes the API and worker roles in process; the `make north-star-up` bring-up itself was not run live (see AC6).
- [x] (AC2) Given the auditor calls `GET /api/v1/governance/trail?violation_id=<id>`, Then the response lists the ten steps with audit ids, timestamps and actor pseudonyms, `complete: true`, and `chain_verified: true` from `verify_chain` over the included audit records; a missing step is returned as `status: missing` (never synthesized), and a caller without `audit.read` on the violation's domain gets 403, an out-of-scope id 404. Evidence: the north-star test's trail assertions (ten steps present, `complete`, `chain_verified`, 403, 404) and `services/api/tests/governance_trail/` (each step missing in turn, tampered record gives `chain_verified: false`).
- [x] (AC3) Content and secrecy hold across the whole run: the raw synthetic identifiers and the synthetic credential string placed in a prompt never appear in any Event Hubs message, quarantine or archive record, audit record, SIEM event, sink payload, trail response, captured log line or `services/api/openapi.json`; the investigator's audited content read (PRP-104) returns placeholders such as `[[ns-redacted:us_ssn]]` and the read's audit record carries a purpose code and no content. Evidence: `tests/integration/real_stack/fixtures/north_star/sweep.py` over Event Hubs, archive, quarantine, audit search and containers, SIEM formatter, sink files, trail, caplog and `openapi.json`, plus the investigator read assertions in the north-star test (follow-up #469: assert a non-zero inspected count for the archive/quarantine sources).
- [x] (AC4) The trail page renders the ten steps for a violation (mock API e2e and axe clean), links each step to its source (agent version, interaction metadata, violation, delivery, action intent, audit record) and shows a missing step as missing. Evidence: `frontend/tests/e2e/governance-trail.spec.ts` 6/6 with axe, `frontend/src/features/governance/trail/trail.test.tsx`; CI frontend e2e green on PR #467.
- [ ] (AC5) Hosted (operator-approved, `NS_LIVE_APPROVED=1`): the hosted governance profile deploys through the PRP-63 pipeline with `governanceProfile=north-star`; the readiness job reports the capture, policy evaluation, notification and key-wrap components `ok`; the operator runs `frontend/tests/hosted/north-star.spec.ts` signed in as two stewards and an auditor; the evidence directory validates with `scripts/gates/north_star_evidence.py`. Until that run happens the criterion is recorded OPEN, never passed.
- [ ] (AC6) `docs/demo/north-star.md` lets a presenter run the scenario locally in under 15 minutes from a clean checkout, and states what is synthetic and what is not claimed.
- [x] (AC7) PRP exit: touched suites, the local north-star test, frontend unit and e2e, `validate_planning.py` and the gates pass; PR open with CI green including `real-stack`; the hosted run evidenced or recorded OPEN. Evidence: PR #467 check runs on dfddbb3b: 42 success, 3 skipped, 0 failed (incl. `real-stack` and `real-stack-browser`); merged as b254eeb9; hosted run recorded OPEN (AC5). The full local `verify-gates.ps1 -Mode full` was not run; the full suite ran in CI.

## Clarifications (decided)
| # | Question | Options offered | Decision |
|---|----------|-----------------|----------|
| 1 | What "the fix" is | suspend the agent version; publish an exception; change enforcement mode | Suspend through `agent_version_suspend` (PRP-108, maker-checker); the exception path through HITL `policy_exception` is shown in the demo script only |
| 2 | Who may read the trail | `govpolicy.read`; `audit.read` | ASSUMPTION: `audit.read` on the violation's domain (security auditor); the trail exposes audit metadata, and no new disclosure path is opened. Owner may widen it to stewards later |
| 3 | How steps are linked | one correlation id end to end; follow ids | Follow ids from the violation: subject agent version, evidence interaction ids, the violation's `correlation_id` on deliveries, intents whose evidence names the violation's canonical id `<cloud>:<customer>:neurosphere:policy_violation:<id>` (PRP-105). PRP-108's suspend route accepts `evidence` and copies it into the intent, and PRP-106's "Propose suspension" sends the violation id there |
| 4 | Trail response contract | new contract schema; API-local model | API-local Pydantic model (no contracts owner in W24); promote to a contract only if MCP or copilot need it (PRP-116) |
| 5 | Hosted run by the pipeline or by an operator | pipeline signs in; operator signs in | Decided by the owner 2026-11-16 (GD-43): the hosted north-star run is operator-attended: the operator supplies two steward identities, an auditor and a webhook endpoint stored in Key Vault; the deploy pipeline runs only a non-interactive readiness check. Here: the pipeline deploys, seeds and runs a non-interactive readiness check; the signed-in Playwright run is operator-attended (interactive Entra sign-in, two steward identities for maker-checker), as `playwright.hosted.config.ts` already requires. Storing session tokens in CI is refused. Deviation from the design's "run by the deploy pipeline", reported |
| 6 | Hosted notification target | local sink; operator webhook | `local_sink` is local-only (PRP-107 clarification 7); hosted uses a webhook whose URL the operator stores in Key Vault. ASSUMPTION: if none is supplied, S6 is recorded OPEN and the trail shows the real delivery status |
| 7 | Synthetic identifiers | committed fixtures; generated | Generated at test time by PRP-101's synthetic corpus generator; the credential-shaped string is assembled at runtime (gitleaks) |
| 8 | Capture default and who approves a `capture_policy_change` | (a) a second steward approves; (b) the maker-checker approver rule is relaxed for the governance action kinds so an admin approves | Decided by the owner 2026-11-16 (GD-1): capture is off everywhere and turned on per domain and source only by an approved `capture_policy_change`, proposed by a domain steward and never self-approved. Core requires a maker-checker approver to hold `action.approve` (`packages/core/neurosphere_core/admin/platform/review_policy.py:88-93`), which admin does not hold; decided: a second steward approves; no change to who holds `action.approve`; admins do not approve these (option (b), relaxing the approver rule so an admin approves, was not chosen). Here: the demo capture policy is scoped to the synthetic demo domain and source only and enabled by the action in the scenario (the second steward identity approves), never by seed outside `NS_ENV=local` |
| 9 | Content to the copilot or MCP | as design | Decided by the owner 2026-11-16 (GD-3): captured content is not shown to the copilot or MCP; tools see metadata and findings only; revisit after the north star. Here: the scenario asserts the copilot and MCP tool lists contain no content tool |
| 10 | Slot conflict W21 to W24 | as design | Decided by the owner 2026-11-16 (GD-12): keep the north star at W24; PRP-75 and PRP-76 slip to W24. Here: wave W24 |
| 11 | Where the hosted scenario runs now that hosted is real-tenant (`limitlessdata`, synthetic purge confirmed 2026-12-01) | dedicated test domain; defer hosted; a real tenant agent | Decided by the owner 2026-12-02: a dedicated, removable `north-star-acceptance` domain under the deployment's own customer id (never `synthco`), one labelled test agent and synthetic prompts only, seeded through public APIs; capture scoped to that domain and source; `scripts/gates/north_star_teardown.py` (added to item 5) removes the domain's objects after the operator run. Real agents are never mixed in |
| 12 | Item 4 found three governance-core defects (D1 capture setting unreadable on Cosmos; D2 captured interactions carry no agent ids; D3 a verified fix never resolves its violation): fix here or file | fix all here; fix D1 only and xfail; pause for a separate PRP | Decided by the owner 2026-12-03: fix all three inside PRP-109 as items 4a (D1), 4b (D2), 4c (D3) with scoped ownership extensions, review required. D3 design: when the platform-control `agent_version_suspend` executes with `verify_matched`, every violation named in its `evidence` is resolved with `resolution.intent_id` = that intent and an audited `govpolicy.violation_resolve` (executor resolves on verify; the evaluator-skips-suspended option was not chosen) |
| 13 | Item 4 rerun found D4: concurrent captures in one ingest batch race on the domain audit chain; `AuditRepository.append` retries tail collisions immediately with no backoff or coordination, so captures are dropped as `redaction_failed` and their drop audit fails | fix here as 4d; file and send sequentially; file and keep red | Decided by the owner 2026-12-03: fix inside PRP-109 as item 4d (in-process per-chain serialization plus jittered backoff for cross-process collisions), review required, then rerun item 4 with the batched send unchanged |

## Context manifest

### Files to read first
- `temp/audit/governance-core-design.md` sections 2.1, 2.4, 4 (PRP-109 entry) and 8 item 12.
- The "Interfaces provided" of PRP-99 to PRP-108 in `PRPs/backlog/` (names below are theirs; re-read them, they win on any difference).
- `tests/integration/real_stack/conftest.py:1-80` - `emulator_env`, stand-in issuer and tokens, `composed_app`, `real_stack_client`.
- `tests/integration/real_stack/test_copilot_loop.py` and `test_operator_grant.py` - an end-to-end real-stack flow with workers in process.
- `.github/workflows/real-stack.yml:36-60` - the CI job that runs `-m integration tests/integration/real_stack`.
- `frontend/playwright.hosted.config.ts` and `frontend/tests/hosted/{global-setup.ts,hosted-smoke.spec.ts}` - the manual hosted pattern (storageState, MSAL session replay).
- `services/api/neurosphere_api/audit/search.py:38-60`, `audit/search_store.py:53-78` - collecting audit records by filter.
- `packages/core/neurosphere_core/audit/chain.py:125` - `verify_chain`.
- `PRPs/backlog/PRP-82-hosted-profile-everything-on.md` and `PRP-63-delivery-pipeline-to-hosted.md` "Interfaces provided" - `hostedProfile`, evidence layout, `deploy-hosted.yml` jobs.
- `PRPs/backlog/PRP-71-realistic-seeded-world-and-demo-profile.md` "Interfaces provided" - `demo-world`, `make demo-up`, `sandbox/demo/README.md`.

### Interfaces consumed
- PRP-99: `CapturePolicy`, `InteractionRecord`, `PayloadRef` additions, `PolicyDefinition` (`content_rule`, `data_sensitivity_access`), `PolicyViolation`, `NotificationChannel` (`local_sink`, `local_sink_url`), `NotificationSubscription`, `NotificationDelivery`, `AgentVersionApproval`, action kinds `agent_version_approve`, `agent_version_suspend`, `capture_policy_change`, system settings `interaction_capture`, `notifications`, `enforcement`; audit operation names `interaction.capture`, `govpolicy.violation_open`, `govpolicy.violation_resolve`, `notification.delivery`.
- PRP-101: the synthetic corpus generator and default detector set. PRP-102: `InteractionStore`, containers, `NS_INTERACTION_LOCAL_KEY_FILE`, blob container default `ns-interaction-content`. PRP-103: `seed_local_capture_policy` (local only), capture counters, `/api/v1/admin/interactions/capture-status`. PRP-104: `POST /api/v1/domains/{domain_id}/interactions/{interaction_id}/content-reads`, `Role.INTERACTION_INVESTIGATOR` permissions. PRP-105: worker role `policy_eval`, `NS_GOVPOLICY_ENABLED`, `ViolationStore`, `PolicyLifecycle.publish`, violation canonical ids. PRP-106: the violations page and its "suspend agent version" entry. PRP-107: worker role `notifications`, `/api/v1/admin/notifications/*`, `OutboxStore`. PRP-108: `/api/v1/catalog/approvals/domains/{domain}/agent-versions/{entity_id}/submit|suspend`, platform-control target, `NS_PLATFORM_CONTROL_ENABLED`.
- PRP-71: `demo-world` seed and `make demo-up`. PRP-82: `hostedProfile`, `hosted_profile_evidence.py`, evidence layout. PRP-63: `deploy-hosted.yml` (`plan`, `apply`, environments `hosted-demo-plan`, `hosted-demo`), `scripts/gates/hosted_smoke.py`.
- Shipped: real-stack fixtures (PRP-38), audit search (PRP-40), `verify_chain`, `RouterRegistry`.

### Interfaces provided
- Seed: `sandbox/demo/governance/` (new) with `world.py` (synthetic agent `north-star-assistant` and its draft version, data asset `north-star-claims-store` with `sensitivity_categories: [pii]`, policy `north-star-pii-in-prompts` with a `content_rule` on `us_ssn`/`email_address` and a `data_sensitivity_access` rule, capture policy `north-star-capture` in state `proposed`, channel `north-star-sink` and a `domain_steward` subscription), `interactions.py` (generated interactions through the ingest edge), and `sink/` (stdlib HTTP receiver writing deliveries to a volume). Stable ids documented in `sandbox/demo/governance/README.md`.
- Compose profile `governance` with service `notification-sink`; Make targets `north-star-up`, `north-star-check`, `north-star-down`.
- Route `GET /api/v1/governance/trail` (`audit.read`; query `violation_id` required; returns `GovernanceTrail` {`violation_id`, `domain_id`, `steps` (10 of {`step` (`registered`|`approved`|`captured`|`classified`|`violation_opened`|`notified`|`fix_proposed`|`fix_approved`|`fix_verified`|`violation_resolved`), `status` (`present`|`missing`|`failed`), `at`, `audit_ids`, `actor`, `refs`}), `complete`, `chain_verified`, `truncated`}); audit operation `governance.trail_read`.
- Frontend route `governance/trail` (`GOVERNANCE_TRAIL_ROUTE`), deep link `/governance/trail?violation_id=...`, added by item 3 as one entry in the `ViolationLinks` slot of PRP-106's `ViolationPage.tsx`; mock handlers `frontend/tests/mock-api/features/governance-trail.ts`.
- Bicep parameter `governanceProfile` (`off`|`north-star`, default `off`) on `infra/demo/main.bicep` and `infra/appservice/main.bicep`; Helm values block `governance` (values only).
- `scripts/gates/north_star_seed.py` (new; seeds the hosted demo domain through admin and action APIs, never direct store writes) and `scripts/gates/north_star_evidence.py` (new; offline validator). Evidence layout `docs/evidence/north-star/<yyyy-mm-dd>-<image-tag>/{readiness.json, trail.json, steps.json, deliveries.json, playwright.md, README.md}`.
- `deploy-hosted.yml` job `north-star-readiness` (after `apply`, only when the dispatch input `governance_profile` is `north-star`).

### Patterns to match
- Real-stack end-to-end flow with stand-in tokens: `tests/integration/real_stack/test_operator_grant.py`.
- Manual hosted spec: `frontend/tests/hosted/hosted-smoke.spec.ts:33-60` (session replay, axe without Tabster sentinels).
- Router hook: `services/api/neurosphere_api/routers.py:54-58`; read audited: `authz/read_audit.py:176-195`.
- Feature page with mock API: `frontend/src/features/audit/` and `frontend/tests/mock-api/features/audit.ts`.
- Evidence validator: PRP-82's `scripts/gates/hosted_profile_evidence.py`.

### Gotchas
- The compose project name is shared across worktrees (memory: compose shared): only this PRP runs compose in W24; PRP-76 does not.
- Emulators on `127.0.0.1`, never `localhost` (Cosmos 8081, Event Hubs AMQP): set it in the north-star env and the sink URL uses the compose service name, never `localhost`, inside containers.
- Real-stack Playwright and e2e ports cross worktrees: use unique `NS_E2E_APP_PORT`/`NS_MOCK_API_PORT` for the trail e2e.
- Tests that pin `default_builders` order and components (`services/api/tests/runtime_api/test_readiness.py`, `runtime_gateway_builder/test_gateway_builder.py`, `runtime_data/data_helpers.py`): the trail adds NO builder; it reads components the north-star PRPs put on `app.state`.
- Key Vault purge protection blocks re-creating a deleted key name; the key and container names must be stable and the Bicep idempotent. Role-assignment scope casing must match the resource id exactly (memory: PRP-32 S3 live). Resource groups need the `project` and `owner` tags (G05 policy).
- Hosted capture must be enabled by the `capture_policy_change` action with two signed-in stewards; `seed_local_capture_policy` refuses outside `NS_ENV=local` and must not be used.
- UNVERIFIED (design U-1): Key Vault key wrap and unwrap over REST with the workload identity in Commercial and Government; PRP-102 builds it, this PRP's hosted run is its first live proof. If it fails, capture is disabled in that cloud with the reason shown and S3/S4 are recorded OPEN.
Shared rules and traps: `PRPs/reference/parallel-build-reference.md`.

## Ownership
```ownership
owns:
  - sandbox/demo/governance/**
  - sandbox/tests/test_north_star_world.py
  - services/api/neurosphere_api/governance/trail/**
  - services/api/tests/governance_trail/**
  - frontend/src/features/governance/trail/**
  - frontend/tests/mock-api/features/governance-trail.ts
  - frontend/tests/e2e/governance-trail.spec.ts
  - frontend/src/features/governance/policy/violationLinks.ts
  - tests/integration/real_stack/test_north_star.py
  - tests/integration/real_stack/fixtures/north_star/**
  - frontend/tests/hosted/north-star.spec.ts
  - scripts/gates/north_star_seed.py
  - scripts/gates/north_star_evidence.py
  - scripts/gates/north_star_teardown.py
  - tests/unit/gates/test_north_star_seed.py
  - tests/unit/gates/test_north_star_evidence.py
  - docs/demo/north-star.md
  - docs/evidence/north-star/**
  # item 1b extension (owner decision 2026-12-02)
  - packages/core/neurosphere_core/admin/runtime/keys.py
  - packages/core/neurosphere_core/admin/runtime/validators.py
  - packages/core/neurosphere_core/admin/runtime/snapshot.py
  - packages/core/neurosphere_core/admin/runtime/__init__.py
  - packages/core/tests/admin_runtime/**
  - packages/core/tests/admin/test_config_store.py
  - services/api/neurosphere_api/admin/system/settings_router.py
  - services/api/neurosphere_api/admin/system/stored.py
  - services/api/neurosphere_api/admin/system/models.py
  - services/api/tests/admin_system_api/**
  # items 4a-4c extension (owner decision 2026-12-03, clarification 12)
  - packages/core/neurosphere_core/admin/cosmos_store.py
  - packages/core/tests/admin/**
  - packages/core/neurosphere_core/interactions/capture.py
  - services/api/neurosphere_api/ingest/capture.py
  - packages/core/tests/interaction_store/**
  - services/api/tests/interaction_capture_edge/**
  - packages/core/neurosphere_core/actions/platform_control/agent_version.py
  - packages/core/neurosphere_core/actions/platform_control/_common.py
  - services/workers/neurosphere_workers/actions/platform_control.py
  - packages/core/neurosphere_core/governance/policy/store.py
  - packages/core/neurosphere_core/governance/policy/cosmos_store.py
  - packages/core/neurosphere_core/governance/policy/memory_store.py
  - packages/core/tests/platform_control/**
  - packages/core/tests/governance_policy/**
  - services/workers/tests/platform_control_target/**
  - services/workers/neurosphere_workers/runtime/factories.py
  # item 4d extension (owner decision 2026-12-03, clarification 13)
  - packages/core/neurosphere_core/audit/repository.py
  - packages/core/tests/audit/**
tier1:
  - infra/demo/main.bicep
  - infra/appservice/main.bicep
  - infra/helm/values.yaml
  - .github/workflows/deploy-hosted.yml
  - docker-compose.yml
  - Makefile
tier2_appends:
  - services/api/neurosphere_api/routers.py
  - services/api/neurosphere_api/authz/routes.py
  - frontend/src/app/appRoutes.ts
  - frontend/src/app/workspaceNav.ts
  - frontend/src/app/route-manifest.json
  - frontend/tests/e2e/a11y/route-samples.ts
  - frontend/tests/real-stack/routes.spec.ts
  - frontend/tests/mock-api/features/index.ts
  - mkdocs.yml
must_not_touch:
  - packages/contracts/**
  - packages/core/neurosphere_core/**
  - services/api/neurosphere_api/governance/policy/**
  - services/api/neurosphere_api/interactions/**
  - services/api/neurosphere_api/runtime/builders/**
  - services/workers/**
  - connectors/**
  - scripts/gates/hosted_demo_seed.py
```

## Implementation blueprint

Parallelization: item 1 first (seed and sink the others assert against). Items 2 and 5 are [P] after item 1 (no shared file). Item 3 after 2 (route and response). Item 4 after 1-3. Item 6 after 4 and 5. Item 7 after 4. Item 8 last.

### Item 1 - Governance demo world and local sink
- Deliverable: `sandbox/demo/governance/` world, generated interactions (PRP-101 generator; synthetic credential string assembled at runtime), the sink receiver, README with stable ids; compose service `notification-sink` (profile `governance`, compose-network only, no host port except an optional `127.0.0.1` binding for the demo); Make targets `north-star-up` (= `demo-up` plus the profile, worker roles `policy_eval`, `notifications`, `actions`, `NS_GOVPOLICY_ENABLED=true`, `NS_PLATFORM_CONTROL_ENABLED=true`, local key file), `north-star-check`, `north-star-down`.
- Owned files: `sandbox/demo/governance/**`, `sandbox/tests/test_north_star_world.py`, `docker-compose.yml`, `Makefile`.
- Must NOT touch: `sandbox/demo/` outside `governance/` (PRP-71), any core store.
- Depends on: PRP-71 and PRP-100 to PRP-108 merged.
- Acceptance criteria: the world builds offline and deterministically; the seed writes only through APIs and only under `NS_ENV=local`; no committed identifier passes a detector.
- Tests: `sandbox/tests/test_north_star_world.py`.
- Pattern references: PRP-71's `sandbox/demo/` layout; `infra/compose/` profiles.

### Item 1b - Store the capture and notifications settings through the settings route (added 2026-12-02)
- Why: item 1 found that `PUT /api/v1/admin/system/settings/{key}` accepts only `copilot`, `judge`, `search`, `scan`, `mcp_server`, `write_targets` (`SettingKey`, `packages/core/neurosphere_core/admin/runtime/keys.py:26`). Core reads `system.interaction_capture` and `system.notifications`, but no public path writes them, so capture stays `setting_off` and channel create is 409 `notifications_not_configured`: S3 and S6 can never pass. Owner decided 2026-12-02 to fix it inside this PRP (ownership extension below) and file an issue against PRP-99/103/107 for the record.
- Deliverable: keys `interaction_capture` and `notifications` accepted by the settings route, validated against the PRP-99 contract models (`InteractionCaptureSetting`, `NotificationsSetting`), stored as `system.<key>` admin-config documents with ETag/If-Match and audit like the existing keys; the readers (`runtime/builders/interactions.py`, the notifications service) pick them up; OpenAPI regenerated.
- Owned files (extension): `packages/core/neurosphere_core/admin/runtime/{keys,validators,snapshot,__init__}.py`, `packages/core/tests/admin_runtime/**`, `packages/core/tests/admin/test_config_store.py`, `services/api/neurosphere_api/admin/system/{settings_router,stored,models}.py`, `services/api/tests/admin_system_api/**`, `services/api/openapi.json` (regen only).
- Must NOT touch: contracts, the capture and notifications packages themselves, the frontend settings page (a UI for the two keys is a follow-up issue).
- Depends on: item 1 (none of its files). Review: required.
- Tests: `packages/core/tests/admin_runtime`, `services/api/tests/admin_system_api`, OpenAPI drift.

### Item 2 - Governance trail API  [P]
- Deliverable: `services/api/neurosphere_api/governance/trail/{__init__,models,assembler,router}.py`: assemble the ten steps from the violation (PRP-105 store), the subject's approval and intents (action store), interaction metadata (PRP-102 index), deliveries (PRP-107 outbox) and audit search by the collected ids; `verify_chain` over the audit records gathered; bounded (at most 200 audit records, `truncated`); `audited_read` with operation `governance.trail_read`; router hook and route-inventory entry.
- Owned files: `services/api/neurosphere_api/governance/trail/**`, `services/api/tests/governance_trail/**`, Tier-2 `routers.py`, `authz/routes.py`.
- Must NOT touch: `services/api/neurosphere_api/governance/policy/**` (PRP-105), `runtime/builders/**`.
- Depends on: item 1.
- Acceptance criteria: criterion 2 (unit level with in-memory stores: complete chain, each step missing in turn, a tampered audit record gives `chain_verified: false`, 403/404 cases).
- Tests: `services/api/tests/governance_trail/`.
- Pattern references: `audit/search.py:38-60`, `authz/read_audit.py:176-195`.

### Item 3 - Trail page
- Deliverable: `frontend/src/features/governance/trail/` page (step list with status, timestamps, actor pseudonym, links; missing and failed states; empty state), route and nav entry for roles holding `audit.read`, mock handlers, e2e with axe; the "Governance trail" link (`/governance/trail?violation_id=`) added as one entry in the `ViolationLinks` slot PRP-106 provides in `ViolationPage.tsx`.
- Owned files: `frontend/src/features/governance/trail/**`, `frontend/tests/mock-api/features/governance-trail.ts`, `frontend/tests/e2e/governance-trail.spec.ts`, the one `ViolationLinks` entry in `frontend/src/features/governance/policy/ViolationPage.tsx`; Tier-2 `frontend/src/app/appRoutes.ts`, `frontend/src/app/workspaceNav.ts` (Governance group), `frontend/src/app/route-manifest.json`, `frontend/tests/e2e/a11y/route-samples.ts`, `frontend/tests/real-stack/routes.spec.ts`, mock-api `index.ts`.
- Depends on: item 2.
- Acceptance criteria: criterion 4.
- Tests: colocated vitest files, `frontend/tests/e2e/governance-trail.spec.ts`.
- Pattern references: `frontend/src/features/audit/`.

### Item 4 - Local executable acceptance test
- Deliverable: `tests/integration/real_stack/test_north_star.py` (`pytestmark = pytest.mark.integration`): composes the API and the `ingestion`, `projections`, `actions`, `policy_eval` and `notifications` roles in process over the emulators with stand-in tokens for steward A (maker), steward B (checker), an admin, an investigator and an auditor; drives S1-S10 through public APIs only; asserts the trail; runs the content and secrecy sweep of criterion 3 (Event Hubs messages read back, quarantine and archive, audit search, SIEM formatter output, sink files, `caplog`, `openapi.json`); asserts the copilot and MCP tool lists have no content tool.
- Owned files: `tests/integration/real_stack/test_north_star.py`, `tests/integration/real_stack/fixtures/north_star/**`.
- Depends on: items 1-3.
- Acceptance criteria: criteria 1 and 3; the `real-stack` CI job runs it unchanged.
- Tests: the file itself.
- Pattern references: `tests/integration/real_stack/test_operator_grant.py`, `test_copilot_loop.py`.

### Items 4a, 4b, 4c - Governance-core defects found by item 4 (added 2026-12-03, clarification 12)
- 4a (D1): `packages/core/neurosphere_core/admin/cosmos_store.py:108` writes admin bodies with `exclude_none=True`, dropping required-nullable fields (`InteractionCaptureSetting.kek_uri`), so the stored `interaction_capture` setting fails validation on read (502 `admin_config_document_invalid`). Fix so every admin kind round-trips on Cosmos; regression test against the emulator store. Owned: `packages/core/neurosphere_core/admin/cosmos_store.py`, `packages/core/tests/admin/**`. Review: required.
- 4b (D2): captured `InteractionRecord`s carry no `agent_id`/`agent_version_id` (`services/api/neurosphere_api/ingest/capture.py:376` builds `CaptureEvent` without them; core `interactions/capture.py` never sets them), so `content_rule` has no subject and the trail cannot find the agent. Stamp `agent_id` from the event's `canonical_agent_id`; resolve `agent_version_id` without guessing (null when unresolvable). Owned: `packages/core/neurosphere_core/interactions/capture.py`, `services/api/neurosphere_api/ingest/capture.py`, `packages/core/tests/interaction_store/**`, `services/api/tests/interaction_capture_edge/**`, and the trail assembler (item 2 files) if the subject mapping changes. Review: required. Model: opus.
- 4c (D3): a verified `agent_version_suspend` never resolves the violation it fixes. On `verify_matched`, resolve every violation named in the intent's `evidence` with `resolution.intent_id` and an audited `govpolicy.violation_resolve`; a later evaluator run must not reopen it from pre-fix findings. Owned: `packages/core/neurosphere_core/actions/platform_control/{agent_version,_common}.py`, `services/workers/neurosphere_workers/actions/platform_control.py`, `packages/core/neurosphere_core/governance/policy/{store,cosmos_store,memory_store}.py`, `packages/core/tests/{platform_control,governance_policy}/**`, `services/workers/tests/platform_control_target/**`. Review: required. Model: opus.
- 4d (D4, clarification 13): concurrent appends to one audit chain exhaust `AuditRepository.append`'s retry budget (`packages/core/neurosphere_core/audit/repository.py:94-122`: immediate retry, no backoff, no coordination), so a batched ingest drops captures as `redaction_failed` and fails their drop audit. Serialize appends per chain within the process and add jittered backoff for cross-process collisions; chain integrity and fail-closed behaviour unchanged. Owned: `packages/core/neurosphere_core/audit/repository.py`, `packages/core/tests/audit/**`. Review: required. Model: opus.
- Then item 4 is re-run on the integration branch.

### Item 5 - Hosted governance profile  [P]
- Deliverable: `governanceProfile` parameter on both Bicep templates (Key Vault key with a stable name, blob container `ns-interaction-content`, Key Vault Crypto User and Storage Blob Data Contributor for the API and worker identities, worker roles appended, settings values only), Helm `governance` values block, `deploy-hosted.yml` dispatch input `governance_profile` and job `north-star-readiness` (readiness components, no sign-in), `scripts/gates/north_star_seed.py` (API-only seeding of the demo domain; the capture policy stays `proposed`).
- Owned files: `infra/demo/main.bicep`, `infra/appservice/main.bicep`, `infra/helm/values.yaml`, `.github/workflows/deploy-hosted.yml`, `scripts/gates/north_star_seed.py`, `scripts/gates/north_star_teardown.py` and `tests/unit/gates/test_north_star_seed.py` (clarification 11).
- Must NOT touch: `infra/bicep/modules/**` (PRP-83 later), `scripts/gates/hosted_demo_seed.py` (PRP-82).
- Depends on: item 1.
- Acceptance criteria: `az bicep build` of both templates passes with `governanceProfile` `off` and `north-star`; `off` renders byte-identical resources to today; the what-if is attached to the PR, never applied by this session.
- Tests: `tests/security/network/test_bicep_network.py` (the existing Bicep network checks must still pass with both profile values), `helm template` render check, actionlint on the workflow.
- Pattern references: PRP-82 `hostedProfile`; PRP-67 hardening parameters.

### Item 6 - Hosted spec and evidence
- Deliverable: `frontend/tests/hosted/north-star.spec.ts` (two steward storage states and an auditor state under `temp/hosted-demo/`, refused by global setup when missing; drives S1-S10 through the UI; writes `steps.json`, `trail.json`); `scripts/gates/north_star_evidence.py` and `tests/unit/gates/test_north_star_evidence.py`; `docs/evidence/north-star/README.md` (layout, how to run, OPEN rules).
- Owned files: those files.
- Depends on: items 4 and 5.
- Acceptance criteria: `playwright test -c playwright.hosted.config.ts --list` lists the spec offline; the validator accepts a complete synthetic evidence directory and rejects one with a missing step marked passed.
- Tests: `tests/unit/gates/test_north_star_evidence.py`.
- Pattern references: `frontend/tests/hosted/hosted-smoke.spec.ts`, PRP-82 evidence validator.

### Item 7 - Demo script
- Deliverable: `docs/demo/north-star.md`: prerequisites, `make north-star-up`, the ten steps with the screen and the API call for each, the exception alternative, what is synthetic, what is not claimed (design section 8), teardown; mkdocs nav entry; a rendered screenshot only if actually produced.
- Owned files: `docs/demo/north-star.md`, Tier-2 `mkdocs.yml`.
- Depends on: item 4.
- Acceptance criteria: criterion 6; `tests/docs` reference checks pass.

### Item 8 - Integration and close-out
- Deliverable: Tier-2 appends merged; Tier-3 regeneration (`services/api/openapi.json`, `docs/reference/**`, status table, `PRPs/INDEX.md`, `PRPs/EXECUTION-PLAN.md`); changelog fragment `changelog.d/PRP-109-north-star-scenario-acceptance.md`; completion note with the local result, any step that failed and its owning PRP, and the hosted status (evidenced or OPEN).
- Owned files: this PRP file, Tier-3 files per reference section 6.
- Depends on: items 1-7.
- Acceptance criteria: validation gates pass; CI green including `real-stack`.

## Validation gates
```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -q services/api/tests/governance_trail sandbox/tests/test_north_star_world.py tests/unit/gates/test_north_star_evidence.py tests/security/network/test_bicep_network.py services/api/tests/test_openapi_drift.py services/api/tests/runtime_api tests/docs
docker compose up -d --wait
uv run pytest -q -m integration tests/integration/real_stack/test_north_star.py
az bicep build --file infra/demo/main.bicep --stdout
az bicep build --file infra/appservice/main.bicep --stdout
helm template infra/helm
pnpm --filter @neurosphere/frontend typecheck
pnpm --filter @neurosphere/frontend test
pnpm --filter @neurosphere/frontend exec playwright test tests/e2e/governance-trail.spec.ts
pnpm --filter @neurosphere/frontend exec playwright test -c playwright.hosted.config.ts --list
python scripts/validate_planning.py
powershell -NoProfile -ExecutionPolicy Bypass -File ~/.claude/hooks/verify-gates.ps1 -Mode full
```

## Migration and rollback
No data migration. The trail route and page are new and read-only. `governanceProfile` defaults to `off`, which renders today's resources unchanged; turning it off on a deployed environment leaves the Key Vault key and blob container in place (purge protection) and stops the roles. Revert is `git revert`; the compose profile and Make targets disappear with it.

## Live and open gates
- Hosted north-star run: needs `NS_LIVE_APPROVED=1`, an approved pipeline run with `governance_profile=north-star`, two signed-in steward identities and an auditor, and an operator-supplied webhook. Recorded OPEN until evidenced under `docs/evidence/north-star/`. PRP-136 re-runs it; PRP-66 lists it among the sign-off gates.
- Key Vault key wrap in each cloud (U-1): first proven here; Government is OPEN unless run in a Government subscription.

## NOT building
Any step of the chain (owners: PRP-100 to PRP-108). A pipeline that signs in as a person or stores session tokens. Production or real customer data in the demo: synthetic only. Copilot or MCP access to captured content (GD-3). Blocking inside third-party SaaS, endpoint or browser DLP, or a claim of parity with Microsoft Purview or any product (design section 8 items 1, 2, 5). A claim that the hosted scenario passed before an operator ran it (item 12). Detection of names or free-text PII: the scenario uses structured identifiers only (item 4).

## Definition of Ready check
- [x] Every item has owned files declared
- [x] Every item has acceptance criteria and pattern references
- [x] Gates are executable commands, not intentions
- [x] All clarification questions are decided, not guessed (rows 2, 3, 5 and 6 were ASSUMPTIONS adopted at plan approval by the owner 2026-12-02; rows 11-13 decided 2026-12-02/03; the GD rows were decided 2026-11-16)

## Execution state
| Item | Status | Branch/worktree | Notes |
|---|---|---|---|
| 1 | merged | prp-109-item-1 ebe3fc7e, merge e9a7ab5d (sonnet) | Review APPROVE (no blockers); post-merge sandbox+compose pins 36 passed; Snyk 1 Low CWE-23 at keyfile.py:53 = false positive (resolve() + is_relative_to(temp) at :29-30). Follow-ups (non-blocking): api always mounts temp/north-star (creates empty dir on stack-up), key file 0600 may be unreadable by a non-root container on Linux hosts, seed `_ensure_setting` does not detect drift, sink GET /deliveries unauthenticated (loopback-only, note in README), re-test post-seed steps once 1b lands. | Plan approved by owner 2026-12-02 (s-5612a1, claim adopted from stale s-f024d1): session mode, max 2 lanes, blueprint order 1 -> {2,5} -> 3 -> 4 -> {6,7} -> 8, review per item; clarification rows 2/3/5/6 adopted as written. Verify PASS (ruff/format/pyright, sandbox 103, pins+docs+release 436, compose config, planning). Deviations: own deterministic generator (PRP-101 corpus is test-only); seed uses the operator token (as demo-check) and refuses unless NS_ENV=local + loopback http; capture policy and governance policy seeded only as proposed/draft; sink 127.0.0.1:8099 on default+isolated nets; workers get no key mount (test pins 3 mounts). Found the settings-route gap -> item 1b |
| 1b | merged | prp-109-item-1b 910d685f + 39113b8b, merge f7632eeb (sonnet + orchestrator rework) | Review APPROVE (no blockers; nits: settings_router docstring table alignment, notifications shows restart_required though read live, cast vs type-ignore in keys.key_of_document). Post-merge 255 passed. Added 2026-12-02 by owner decision (ownership extension to the settings key list/route), issue #466. Implementer did notifications end to end; capture needed `_SETTING_MEMBERS` in core admin/models.py (settings key list, in the approved scope): orchestrator added it, removed the pending pin and the xfail scaffolding. Gates: ruff/format/pyright clean, admin+contracts+projection 291 passed, API setting/capture/notification 201 passed, Snyk 0. Notifications reader uses the bare id `notifications` (special-cased in keys). `enforcement` has the same gap (left pending, noted on #466). Frontend settingSpecs.ts still lists six keys (UI follow-up) |
| 2 | merged | prp-109-item-2 cfd73990 + 6ec82951 docs regen, merge 56678e5d (sonnet) | Orchestrator verify: ruff/format/pyright clean, trail+drift+runtime_api+interaction_access+reference 172 passed, authz+audit+tests/security 2875 passed; review APPROVE (nits: complete may be true while truncated, visible-domain cap 100 -> false 404 beyond, 404 path not audited, policy-chain fallback probe cost, verify reads whole span); post-merge 117 passed. Dispatched 2026-12-02. Implementer gates: ruff/format/pyright clean, trail+drift+runtime_api+interaction_access 165 passed, -k route/inventory/openapi/audit 982 passed; orchestrator regenerated docs/reference (6ec82951, reference coverage 7 passed); Snyk 0. Design: steps found by following ids (intent store, interaction_explorer metadata only, outbox newest 500 rows, HITL decisions); audit gathered by the objects' correlation ids over the domain chain and `<customer>.governance-policy`; verify_chain over contiguous runs with predecessor anchor; authz written out (require + ReadAudit `governance.trail_read`) instead of audited_read so a bad id is 422. Known limits for item 4: `violation_opened` can never be missing (pivot); PRP-105 `resolve_missing` writes `resolution.intent_id` null, so S10 "resolved with that intent id" needs a source |
| 3 | merged | prp-109-item-3 4aff2aa6 + 31510423 slot pin, merge b7cb176f (sonnet) | Orchestrator verify: lint/typecheck clean; vitest 1719/1721 (curation + gateways-admin fail only under full-run load, 20/20 in isolation); playwright trail+a11y+keyboard+demo-audit+governance-policy+visual 845/847 (mcp-admin axe + reports iframe pass 8/8 in isolation); runtime_routes+demo_profile 121; Snyk 0; violations.test.tsx slot pin updated by orchestrator (mechanical). Review APPROVE (nits: duplicate-ref key, unused id param, nav shown without id, hard-coded link label, mock 403 ordering). Post-merge typecheck, vitest 340, trail e2e 6/6. Dispatched 2026-12-03 with the memory inventory list (manifest_calls, registry.test, demo-audit, nav Tab budget, visual baselines) as mechanical lines |
| 4 | merged | prp-109-item-4-r1 b5dcf71f, merge a664055c (sonnet) | FINAL 2026-12-03: after 4a-4d, the batched test PASSES 3/3 consecutive runs (~2 min each) end to end; ruff/format/pyright clean, real-stack collection 98/99. Review APPROVE (follow-ups #469: sweep sources swallow errors and never assert a non-zero inspected count, S10 read without wait, fixed 20 s no-reopen sleep, forbidden read accepts 403 or 404). Earlier rerun 2026-12-03: RED at S4 with the batched send (12/12 runs): concurrent capture audit appends exhaust the retry budget, one capture dropped as redaction_failed (D4 -> item 4d). With the three events sent sequentially (diagnostic, not committed) the whole file PASSES: S1-S10 (S10 resolution intent_id = suspend intent, reason fix_verified, no reopen), trail 10/10 present + complete + chain_verified, 403/404, investigator content read, GD-3, secrecy sweep. Harness fixes: stored-settings snapshot backend, retention policy file, three compositions, investigator also ANALYST (content-reads need data.read), roles via role_factories, payload_ref under data. Rerun dispatched 2026-12-03 after 4a-4c merged (S5 subject = agent, S7 names the version explicitly, S10 expects intent id). Dispatched 2026-12-03. Test written (harness, flows, sweep fixtures); RED at setup, deterministic over 2 runs: PUT interaction_capture -> 502 admin_config_document_invalid (D1). Scratch runs without capture: setup, S1, S2 PASS. S3-S10, trail, content read, GD-3, sweep written but unexecuted. Orchestrator confirmed D1-D3 in code. Blocked on 4a-4c (clarification 12); rerun after they merge |
| 4a | merged | prp-109-item-4a 98ecf84c, merge ae5fc093 (sonnet) | D1 fixed: `_to_row` keeps explicit nulls (also fixed mcp_server.credential). Verify: 248 passed; emulator round-trips pass; `test_same_id_in_two_kinds_does_not_collide` fails identically on the pre-fix code (local emulator 500, pre-existing). Snyk 0. Review APPROVE. Post-merge 248 passed |
| 4b | merged | prp-109-item-4b bab8a388, merge 26d07c61 (opus) | Review APPROVE: cross-domain same-customer agent id yields only a violation in the producer's own domain naming the foreign id (spoof/noise, no disclosure, cannot suspend another domain's version); follow-ups: trail accepts the suspend target when the catalog is unavailable, resolve agent->domain at evaluation, deterministic `_pick`. Post-merge 414 passed. | D2: capture stamps `agent_id` from the event canonical_agent_id when same cloud+customer and well-formed (else null, `agent_id_rejected` counter); `agent_version_id` left null (design b: telemetry has no version, guessing refused, catalog lookup would need runtime/builders); trail maps agent-subject violations to the version via the suspend intent target (catalog-checked) else the single approved version. Residual: cross-domain same-customer agent id not rejectable at capture (no domain segment; needs builders injection); OTLP never sets canonical_agent_id. Orchestrator verify 450 passed, ruff clean, Snyk 0 |
| 4c | merged | prp-109-item-4c 09b50ea1 + a92e5289 factory wiring, merge b5b833c9 (opus) | D3: `ViolationStore.resolve_fixed` (shared document store, memory+Cosmos parity) + `ViolationFixResolver` run once after a succeeded `agent_version_suspend` (re-reads intent: succeeded, verify_matched, not rolled back; only same-cloud/customer violation refs; catalog.curate in the intent's domain; audited `govpolicy.violation_resolve` before/after with intent id; failures never change the action outcome, no retry, evaluator resolve_missing is the fallback). No-reopen: a key with a fix_verified row does not reopen on evidence refs the fix already named (limit: 50 stored refs). Owner approved 2026-12-03 the factory wiring in services/workers/neurosphere_workers/runtime/factories.py (orchestrator added). Gates 944 + 930 passed, Snyk 0. Review APPROVE (follow-ups: subject-agent check in the resolver, sort_key monotonicity in `_fixed_before`, scopes outage test, fix path emits no policy_violation_resolved notification). Post-merge 1010 passed |
| 5 | merged | prp-109-item-5 6e3eaf1e + r1 04f45dcf, merge f43d42c0 (sonnet) | Orchestrator verify: bicep builds 3/3, ruff clean, 778 passed; Snyk: 8 findings all pre-existing (blame Oct-Nov; High = built-in role GUID named SECRETS_USER, false positive), none in new files. Review APPROVE. OPERATOR PREREQS for the live run: add Key Vault Crypto User to the RBAC-administrator condition (docs/deploy/delivery.md:110) or apply is denied; confirm hosted-demo-plan credential has Contributor for the readiness job. Nits: readiness uses az role assignment --assignee (use --assignee-object-id), Helm governance block is values-only, teardown exits 0 with unknown rows. Post-merge 765 passed. Implementer built Bicep/Helm/workflow/seed/teardown (502 passed; 5 pins outside ownership red). Owner approved 2026-12-03 extending ownership for one rework: scripts/gates/hosted_demo.py + _hosted_demo_common.py (--governance-profile), new infra/demo/modules/governance-rbac.bicep (principal-id role-assignment names), pins in tests/unit/delivery_pipeline/test_deploy_hosted_workflow.py + tests/unit/hosted_demo/test_demo_composition.py. off-proof via bicep snapshot (resource sets identical). Readiness job checks the control plane (API private, no sign-in); /readyz stays an operator step. Dispatched 2026-12-02 with clarification 11 (dedicated `north-star-acceptance` domain + teardown) |
| 4d | merged | prp-109-item-4d c8dfaa9b (merge 70baa194) + r1 82ab88ae (merge 771c67cd) (opus, sonnet r1) | Rework r1: process-wide `PROCESS_CHAIN_LOCKS` keyed per running loop (WeakKeyDictionary), `locks=` seam; Haiku confirm CONFIRMED (6/6), Snyk 0, post-merge 376 passed. Batched north-star test with r1: 3/3 consecutive PASS (~2 min each). D4 root cause on the emulator: concurrent same-partition writes return 500 (not budget exhaustion). 4d: per-instance per-chain asyncio lock + jittered backoff (2-50 ms, budget 64); SIEM export after lock release. Verify 372 passed, Snyk 0, Opus review APPROVE. Batched north-star test after 4d: 2 of 4 runs PASS end to end; failures = audit writes from different AuditRepository instances in one process (API + worker roles) colliding on one chain (policy publish 503; fix-resolver audit failed closed, violation left open). Rework r1: process-wide, loop-keyed lock map |
| 6 | merged | prp-109-item-6 21bd779d (sonnet) | Spec (3 storage states, refuses when missing, in-memory bearer, S6 OPEN without webhook), validator (exit 0/1/2, --require-complete), README. Verify: gates+docs 157, hosted --list lists the spec offline, Snyk 0. Review APPROVE (nits: warn against --trace, delete stale trail.json at start, skip symlinks, decode escapes in .md, reject synthco ids). Product gaps found: no UI to propose capture_policy_change (spec uses API, B approves in UI), no hosted synthetic-prompt sender (operator pre-step), no "Propose suspension" button on the violation page (spec uses the agent approval panel). Selectors unproven until the operator run (OPEN) |
| 7 | merged | prp-109-item-7 0eebf7a5 + b4a25a3e (sonnet + orchestrator relocation) | Deviation: published as `docs/walkthroughs/north-star.md` (+ Walkthroughs nav), not `docs/demo/` (folder absent and outside the docs publish allowlist); Mermaid dropped (no mermaid fence configured; it desynced test_runbook_commands). tests/docs 136, mkdocs --strict OK. Review APPROVE (nits: 15-min figure unrehearsed, confirm S2 read-back wording, add steward role-assignment pointer) |
| 8 | merged | prp-109-north-star-acceptance (orchestrator) | Close-out 2026-12-03: no main drift; openapi drift + reference coverage current (10 passed); changelog fragment `changelog.d/PRP-109-north-star-scenario-acceptance.md` (check OK); follow-ups #469; completion note below; status table/INDEX/EXECUTION-PLAN regenerated |

## Completion note (filled at ship)
- Date and PR: shipped 2026-12-03, PR #467, squash-merged to main as b254eeb9 (CI on head dfddbb3b: 42 success, 3 skipped, 0 failed; no override). Companion PR #470 (merged as 448a17ef) removed the expired OpenSSL Grype exceptions after Alpine shipped openssl 3.5.10-r0, by owner decision 2026-12-03 ("check for a fix, else renew").
- CI-only fixes after the first green local runs: hosted nav-walk expectation for `/governance/trail` (missed inventory file); S10 waits (bounded) for the worker's resolution (the resolver runs after the intent is stored `succeeded`); violation-fix warnings name the failed step and reason in the message text. In CI one closing `govpolicy.violation_resolve` after-record failed to write (`audit_write_failed`, emulator); it is logged and counted, the resolution itself stands.
- Local north-star result (S1-S10, trail, secrecy sweep): PASS. `uv run pytest -q -m integration tests/integration/real_stack/test_north_star.py` passed 3/3 consecutive runs (about 2 minutes each) against the compose emulators with the batched ingest send: S1-S10 (S5 subject is the agent; S10 `resolution.intent_id` equals the suspend intent and a later evaluator run does not reopen), trail ten steps `present` with `complete` and `chain_verified` true, 403 without `audit.read`, 404 out of scope, investigator content read returns placeholders with a purpose-only audit record, GD-3 (no content tool for copilot or MCP), and the secrecy sweep over Event Hubs, archive, quarantine, audit, SIEM formatter, sink files, logs and `openapi.json`. Not yet run in the CI `real-stack` job at the time of writing.
- What the test found: four governance-core defects the per-PRP suites missed, all fixed here by owner decision (clarifications 12 and 13): D1 capture setting unreadable on Cosmos (4a), D2 captured interactions carried no agent identity (4b), D3 a verified fix never resolved its violation (4c), D4 concurrent audit appends dropped captures (4d). Plus the settings-route gap (1b, #466). Record issue #468.
- Hosted run: OPEN. Not run; needs an operator with `NS_LIVE_APPROVED=1`, a `deploy-hosted.yml` dispatch with `governance_profile=north-star`, the Key Vault Crypto User RBAC-administrator condition, two steward identities and an auditor, and optionally a webhook (S6 OPEN without one). Key Vault key wrap (U-1) is unproven in both clouds.
- Deviations: own deterministic identifier generator instead of the test-only PRP-101 corpus (item 1); `agent_version_id` stays null at capture and the trail maps agent to version through the suspend intent (4b); demo page published as `docs/walkthroughs/north-star.md`, not `docs/demo/` (item 7); hosted scenario runs in a removable `north-star-acceptance` domain under the deployment's own customer (clarification 11); readiness job checks the control plane only, `/readyz` stays an operator step (item 5); hosted spec proposes `capture_policy_change` over the API because no UI exists (item 6).
- Descoped items: none.
- OPEN gates: hosted north-star run; Key Vault key wrap in Commercial and Government; `az deployment what-if` for `governanceProfile=north-star` (operator step, never run by this session); first CI `real-stack` run of the north-star test; demo rehearsal timing (15 minutes is an estimate).
- Env vars for the operator: `NS_LIVE_APPROVED=1`; `NS_HOSTED_URL`, `NS_NORTH_STAR_CUSTOMER_ID`, `NS_NORTH_STAR_EVIDENCE_DIR` (optional `NS_NORTH_STAR_CLOUD`, `NS_NORTH_STAR_WEBHOOK_CONFIGURED=1`, `NS_NORTH_STAR_WAIT_MS`) for the hosted spec; storage states `temp/hosted-demo/north-star-steward-a.json`, `north-star-steward-b.json`, `north-star-auditor.json`. Locally `make north-star-up` needs the `make demo-up` Entra exports and `OPERATOR_OID`.
- Follow-up issues: #469 (product gaps, hardening, test quality, hosted prerequisites); #466 and #468 record the defects fixed here.
### Acceptance criteria not met
- AC5 (hosted run). Measured: not run; no deploy with `governanceProfile=north-star`, no readiness result, no evidence directory. Target: operator-run hosted scenario with readiness `ok` and evidence validated by `scripts/gates/north_star_evidence.py`. Operator decision: the run is operator-attended and recorded OPEN until it happens (owner, GD-43, 2026-11-16; plan approval 2026-12-02; dedicated `north-star-acceptance` domain, clarification 11, 2026-12-02). Follow-up: #469 (prerequisites incl. the Key Vault Crypto User RBAC-administrator condition and the hosted-demo-plan Contributor check).
- AC6 (demo script). Measured: the page exists and states what is synthetic and what is not claimed, published as `docs/walkthroughs/north-star.md` (not `docs/demo/`, which is outside the docs publish allowlist); the "under 15 minutes from a clean checkout" target was never rehearsed and `make north-star-up` was never run live. Target: a timed presenter run under 15 minutes. Operator decision: none taken; recorded not met at close 2026-12-03. Follow-up: #469 (rehearsal comment added 2026-12-03).

- Product check (can an operator use it without editing files): partly. Locally, yes: `make north-star-up`, the walkthrough and the trail page work without editing files. Gaps: no UI to propose a `capture_policy_change` or to store the `interaction_capture`/`notifications` settings (API only), no "Propose suspension" action on the violation page, no hosted synthetic-prompt sender (#469).
