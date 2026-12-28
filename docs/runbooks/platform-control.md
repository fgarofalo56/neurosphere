# Platform-control actions

Status date: 2026-11-29. PRP-108 adds a write target for **NeuroSphere state change**,
not a change to an external agent, gateway or model deployment. All five kinds use the
shared durable action executor: draft, validate, exact confirmation, maker-checker approval,
apply, read-back verification and recorded outcome. The connector supports internal state in
Commercial and Government; cross-cloud targets are refused (`cloud_boundary_mismatch`).
This is not live Government evidence or an authorization/compliance claim.

## Kinds and exact targets

Use the stored AgentVersion catalog id, including its real source qualifier. Do not invent an
AgentVersion id or target the catalog Policy projection instead of the governance definition.
The target's `entity_type` must match the table; cloud, customer and domain must be in scope.

| Action kind | Target entity type and canonical id | Version and effect |
|---|---|---|
| `agent_version_approve` | `agent_version`; `<cloud>:<customer>:<source>:agent_version:<id>` (existing catalog id) | Catalog ETag; records approved approval, activates a draft; active stays active |
| `agent_version_suspend` | `agent_version`; same stored catalog id | Catalog ETag; records suspended approval, leaves lifecycle unchanged |
| `capture_policy_change` | `capture_policy`; `<cloud>:<customer>:neurosphere:capture_policy:<id>` | `v<N>` stored version, `v0` for a new proposal; propose, activate, suspend or retire |
| `governance_policy_publish` | `governance_policy`; `<cloud>:<customer>:neurosphere:governance_policy:<id>` | `v<N>` policy version plus digest checks; publish or retire, verify definition and catalog projection |
| `enforcement_mode_change` | `enforcement_binding`; `<cloud>:<customer>:neurosphere:enforcement_binding:<id>` | `v<N>` configuration version; test prior mode, replace with off, audit or enforce |

Binding modes default to audit; enforce requires an approved mode-change intent. Dry run refuses
`point_cannot_enforce` where the point cannot block (including gateway in Government). A stored
mode change proves only NeuroSphere's binding state, not that an external enforcement point
applied it. Gateway/tool-call/SDK effects need PRP-112 to PRP-114.

## Who proposes and approves

A proposer needs `action.propose` in the target domain. Capture enablement is proposed by a domain
steward, per domain and source; capture remains off until an approved activation executes.
A **second domain steward** holding `action.approve` in the target domain approves every kind. Maker
and approver each need their own policy-store row there: see
[The first administrator](identity-admin.md#1-the-first-administrator).
The maker cannot self-approve, even if a stored maker-checker review policy says
`self_approval_forbidden: false`; the pin wins and logs `self_approval_pinned`.
An admin role alone cannot propose or approve these changes. No approver-permission override
using `config.manage` or `govpolicy.manage` is shipped. The worker writes under its own derived
scope and needs `catalog.curate` in the target's domain for all five kinds, so it must hold a role
such as `domain_steward` there. With `viewer` alone (what `bootstrap-worker` grants) validation
fails: the `target_dry_run` check reads `worker_scope_denied`.

The API plans each change under the worker's identity, so `NS_WORKER_OBJECT_ID` must be set on the
API as well as on the workers. Unset, every dry run ends `worker_scope_unavailable`. The hosted
Bicep sets it on both sites. In the Helm chart put it under `env`, which reaches every pod.

## AgentVersion UI and REST

Open an AgentVersion on the catalog entity page. The **Agent approval** panel shows stored
approval (missing approval reads `not_required`), registration rule results, binding modes,
evidence ids and an open intent. A reader needs `data.read`; a proposer sees **Submit for
approval** and **Suspend agent version**.

1. Submit runs the registration checks for `registration_required`, `required_owner` and
   `required_approval`, records trusted prerequisites on the intent, and writes no entity.
   Audit mode shows the findings; enforce mode refuses a failing blocking rule with
   `registration_blocked`. Checks older than 60 seconds require resubmission.
2. Review the server-issued exact JSON Patch, target and version in **NeuroSphere state change**.
   Confirmation requests approval; it does not execute or activate anything.
3. Follow **Open the review item** to the existing review UI. A second steward approves there;
   the action worker executes. Refresh the entity/status and inspect the action outcome; do
   not treat awaiting approval as success. Approved execution stamps decision/audit/policy
   evidence and activates a draft; rejected or pending status comes from the intent, not an
   ordinary entity edit.
4. Suspension accepts a reason code and optional canonical evidence id in the panel. REST
   accepts up to ten evidence ids, copied unchanged into the intent; out-of-scope evidence is
   refused (`evidence_out_of_scope`). Suspension records approval state only; it does not stop
   an external workload. A later new approve intent can restore approval.

Approval routes use the prefix `/api/v1/catalog/approvals`:

| Method | Suffix | Permission |
|---|---|---|
| POST | `/domains/{domain}/agent-versions/{entity_id}/submit` | `action.propose` |
| POST | `/domains/{domain}/agent-versions/{entity_id}/suspend` | `action.propose` |
| GET | `/domains/{domain}/agent-versions/{entity_id}` | `data.read` |
| GET | `/domains/{domain}/pending` | `data.read` |

### Drafting other kinds

Use `POST /api/v1/actions/domains/{domain}/intents` for capture and binding changes. Capture
has no authoring UI here; propose carries a full configuration body, then activate is a separate
approved intent. Its bounded patch tests `/version`, replaces `/state` with `proposed`, `active`,
`suspended` or `retired`, and includes `/policy` only for propose. Never put captured content
or detector matches in a policy body, reason or evidence.

The existing policy UI can draft publish/retire and link to the shared action workflow.
Binding mode drafting remains REST-only here (the PRP-106 proposal controls, issue #427, are
not delivered by PRP-108). Governance definitions, bindings and capture policies are not catalog
entities: their governance drafting through copilot/MCP waits for **PRP-116**. Do not retarget
at a Policy projection or create a fake catalog entity. AgentVersion drafts through REST,
`ActionApi` (copilot seam), and MCP `draft_action` share the same intent/executor path; this does
not mean a new governance copilot UI or tool has been shipped.

## Operator disable and deployment prerequisites

Set exactly:

```bash
export NS_PLATFORM_CONTROL_ENABLED=false
```

Apply this process setting to **both API and actions worker**, then restart those processes.
Default is true when required stores are configured. False registers no platform-control target:
the five kinds become advisory with no supported write connector, drafts remain visible and
cannot execute through that target. It does not erase already executed approval/audit records,
undo published policies, stop previously enabled capture, or disable external write targets.
For an immediate execution stop without restart use the existing
[action-plane kill switch](action-plane-kill-switch.md); process disable is not a hot switch.

Rollback snapshots require Cosmos container `platform_control_snapshots`, partition key
`/customer_id`, container `defaultTtl: -1` enabling per-item TTL, and a **90-day** per-document
TTL (`7776000` seconds). Snapshots are create-only per customer and action/intent; identical
retries are a no-op, conflicting prior state is `prior_state_conflict`. They hold prior
configuration, never captured content or detector matches. TTL expiry makes snapshot-based
rollback unavailable; it is not the audit retention policy.

The registry and compose export declare this new container. Hosted Bicep
`infra/demo/modules/cosmos-data.bicep` loads that export at build time; **a new hosted Bicep
container deployment is required before enabling/verifying hosted writes**. Entra data-plane
identity does not provision containers. This PRP has not deployed it or measured hosted
readiness. The operator must also configure the existing governance/capture/catalog stores,
audit store and action-worker identity/roles; platform-control alone does not enable capture
or provision an enforcement point.

## Execution, retries and rollback

The executor rechecks permission and target/version, recomputes dry run and binds execution to
the approved intent/confirmation. Apply and rollback are audited before and after. Verification
reads the actual stores, not the apply result; a mismatch triggers rollback and records the
outcome, never a pretend success.

A refusal (permission, validation, a missing target) ends the intent as `failed` with its reason;
nothing retries it. If the refusal came from the apply and the target could not be read back
either, the execution record carries `operator_attention`. A transient failure is retried after 5
seconds, doubling to 5 minutes, 15 times at most; then the intent fails with
`retry_budget_exhausted` and the record names the last cause in `last_transient_reason`. An
applied change that can no longer be read back is rolled back. Only the emergency disable holds an
intent in `executing` without a limit. After a failure, fix the cause and draft the change again.

Do not replay raw store writes or manufacture approval evidence. Refresh failed or
expired confirmation state and create a fresh draft for changed targets; never confirm an old
hash. Check action status and read-back after recovery.

- AgentVersion rollback restores prior approval/lifecycle state under concurrency checks.
- Capture rollback restores the snapshot as a new version; a newly created policy is retired,
  not deleted. Missing/expired snapshots produce `rollback_unavailable` without a write.
- Publish rollback retires the just-published version, lets the projection fall back to a
  still-published version (or deprecated), and restores prior binding modes. It does **not**
  restore a version to draft. Retire cannot be undone (`rollback_unavailable`).
- Binding rollback restores the prior mode; a later intervening change can yield `not_needed`.

Publish rollback turns off only the bindings that publish created. Every rollback refuses a target
outside the intent's domain (`target_domain_mismatch`). A `previous_version` sent in a capture
policy body is ignored; the server records the version it replaced. Do not promise arbitrary
historical undo.

## Security boundary and evidence

The concrete ordinary-catalog forgery fix clears caller-supplied AgentVersion approval on
create/import and preserves the stored approval on PUT. Ordinary catalog service creation still
accepts lifecycle `active` **without the registration enforcement check**. The approval submit
route is gated, but universal registration activation enforcement is **deferred to PRP-76**:
call `RegistrationCheck` at the ordinary catalog activation path and refuse
`registration_blocked`. Approval forgery protection is not proof that all activation is governed.

Audit operations include `catalog.approval.submit`, `platform_control.apply`,
`platform_control.rollback` and the executor/lifecycle records. Evidence contains ids, versions,
scopes, stages and digests; activated capture carries approved intent/decision evidence,
published definitions and AgentVersion approval carry their recorded audit links. The connector
stamps the `audit_id` of the audit record written for the approval decision. An approval without
that record is not executed (`intent_evidence_required`). Changes applied before this was fixed
(issue #435) carry the decision id instead. Audit/evidence never contains interaction content or
detector matches.
These are evidence aids, not an ATO or compliance determination.

## Evidence and OPEN gates

Core/API/worker/security tests exercise approved execution and read-back on in-memory twins;
Cosmos snapshot tests cover create-only storage, customer partitioning and TTL configuration.
The AgentVersion unit and mock-browser tests cover submit, exact confirmation, suspension,
read-only status, keyboard/axe checks and stale-confirmation recovery. They do not prove a
second-person activation in a hosted product. Item-6 rework browser result: 5 passed; item-7
post-merge security/API: 102 passed (execution-state evidence in PRP-108).

OPEN: manual screen-reader review; hosted Bicep container deployment and operator product run
(PRP-109); full local gate and refreshed PR CI. At PR #433 head `e5e9a487`, Python CI failed
API-reference drift while frontend, real-stack-browser, image scans, dependency audit and CodeQL
passed. Regeneration fixes the local drift; new-head CI must still run. No hosted deployment,
live cloud run, manual screen-reader sign-off or certification is claimed.
