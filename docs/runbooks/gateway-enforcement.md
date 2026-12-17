# Gateway enforcement (APIM)

Status date: 2026-12-17. This runbook covers PRP-112: how a published `model_allow_list` policy
in enforce mode becomes a NeuroSphere policy fragment on a managed Azure API Management gateway,
what that blocks, and what it does not.

Verification status: the whole path (compile, translate, apply, verify, roll back, record,
check, remove) is verified on the in-memory gateway twin only. The live gateway step of G17 has
not run; it is OPEN and handed to PRP-136. Nothing in this runbook says the control works on a
real gateway.

## What is blocked, and where

| Blocked | Not blocked |
|---|---|
| A model call through a NeuroSphere-owned `ns-grant-*` product on a managed (manage mode) APIM gateway in Azure Commercial, when the deployment it names is not on the policy's `allowed_deployment_ids` list. The gateway answers 403 with code `ns_deployment_not_allowed`. | Traffic that does not pass through that gateway, or passes through a product NeuroSphere did not create. |
| A call that names no deployment at all (no `deployment-id` path parameter and no body `model`). | `allowed_models` entries (model name and version). Requests carry a deployment, not a model, so these stay audit-only and the policy engine reports them as violations from telemetry. |
| | Anything on a gateway in observe mode, and anything in Azure Government. |

The fragment reads the deployment from the `deployment-id` path parameter of the Azure OpenAI
route, else from the body `model` field (read with `preserveContent: true`). A body that is not
JSON makes the expression throw: the call fails closed as a gateway policy error, not as the 403.
How that error and streamed responses look on a real gateway is unverified until PRP-136. Source
notes: `connectors/reference/apim-gateway/ENFORCEMENT-VERIFICATION.md`.

NeuroSphere only writes resources it created. Fragments are named `ns-gov-*`; product policies
it edits are the `ns-grant-*` product policies recorded by grant publish apply records. Any other
fragment or product policy is refused with `resource_not_owned` and nothing changes.

## Two approvals, then a canary

1. Publish the policy (an approved `policy_publish` intent, PRP-108). The lifecycle creates a
   `gateway` binding in audit mode. An audit binding never writes to the gateway: apply is
   refused with `binding_not_enforce`.
2. Move the binding to enforce (an approved `enforcement_mode_change` intent, PRP-108). This is
   the first approval.
3. On `/governance/enforcement`, choose the gateway (for a binding without a target) and select
   "Apply to one product (canary)". The page shows the exact binding, gateway, ETag and diff in
   the confirmation dialog, then drafts a `gateway_policy_apply` intent. The intent has a dry-run
   plan and a `test /plan_digest` guard, needs its own approval, and the proposer cannot approve
   it. This is the second approval.
4. After the action has executed and verified, select "Record result" on the page (or
   `POST .../record` with the intent id). The binding becomes `applied` with `last_verified_at`.
5. Repeat with "Apply to all products" (`rollout: all`). It is a separate intent with its own
   approval.
6. "Check gateway" (`POST .../check`) dry-runs the last recorded plan against the gateway and
   reports `drifted` when a fragment or include is missing. It never writes.

To stop enforcing, move the binding back to audit (approved `enforcement_mode_change`), then
"Remove from gateway". Remove restores each product policy NeuroSphere changed, deletes its
`ns-gov-*` fragments, and recording it sets the binding back to `pending`.

A failed verify rolls the change back through the executor and the intent ends `rolled_back`.

## Routes and permissions

All under `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings`.

| Route | Permission (in the binding's domain) |
|---|---|
| `GET` list, `GET .../{binding_id}` | `govpolicy.read` |
| `POST .../apply`, `POST .../remove` (draft an intent) | `action.propose` |
| `POST .../record`, `POST .../check` | `govpolicy.manage` |

No route changes a binding's mode. A binding of another domain, customer or cloud answers 404
like a missing one. `tests/security/authz/test_governance_gateway.py` covers every route against
every ABAC dimension.

## Refusals

| Reason | Meaning |
|---|---|
| `binding_not_enforce` | The binding is in audit or off. |
| `gateway_observe_mode` | The gateway is in observe mode; NeuroSphere does not write to it. |
| `government_audit_only` | Government: audit only, the gateway cannot be managed in this cloud. |
| `gateway_registry_unavailable` | Gateway management is not enabled in this deployment. |
| `gateway_not_found` | The named gateway is not registered in the domain. |
| `policy_not_published` | The binding's policy is not published. |
| `resource_not_owned` | The gateway holds a fragment or product policy NeuroSphere did not create. |
| `intent_not_recordable`, `intent_superseded` | Record was given an intent that has not succeeded and verified, or a newer change was recorded since. |
| `nothing_to_check` | No apply has been recorded on that gateway. |
| `canary_required` | `rollout: all` was asked before a verified canary apply. |

## Government

Gateway enforcement is Commercial only. In Government the bindings page and the API say
"Government: audit only, the gateway cannot be managed in this cloud" and nothing is drafted.
Learn has no statement on AI-gateway policy availability in Azure Government.

## Live check (G17, OPEN)

`scripts/gates/g17_apim_enforce_live.py` drives the product path against a throwaway gateway the
G17 manage run registered in the Limitlessdata subscription. It refuses without
`NS_LIVE_APPROVED=1`, runs no `az` command, never targets the Loom APIM, and writes
`docs/evidence/G17/enforce-*.md` only after a live step ran. It has not been run; PRP-136 owns it.
