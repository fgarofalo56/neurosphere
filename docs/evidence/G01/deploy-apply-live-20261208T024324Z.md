# G01 live deploy apply (PRP-55 runner): PASS

- Run at: 2026-12-08T02:43:24Z (2026-12-07 local), PRP-66 item 3, operator-approved in the session
  (target throwaway resource group in Limitlessdata - Main, eastus2; cap USD 15 shared with the
  item 4 uninstall), `NS_LIVE_APPROVED=1` on this command only.
- Script: `scripts/gates/deploy_apply_live.py`, exit 0. Machine-readable result beside this file:
  `deploy-apply-live-20261208T024324Z.json` (written by the script, moved here from
  `docs/evidence/PRP-55/` because that path is not this PRP's).
- Cloud: Azure Commercial (`NS_CLOUD=commercial`), region eastus2, subscription tokenised as
  `sub-02b200b4cbb3`. Auth: `DefaultAzureCredential` (Azure CLI user), no key.
- Spend: cap USD 15 (items 3 and 4 together). Actual cost not measured (Cost Management lags);
  one empty Standard storage account lived about two minutes.

## Environment (throwaway, deleted the same day)

| Field | Value |
|---|---|
| Resource group | `rg-ns-prp66-apply`, created by the operator session with `az group create`, tags `project=neurosphere`, `owner`, `env=gate`, `prp=PRP-66`, `delete-after=2026-12-09` (the runner never creates or deletes a group, by design) |
| Deployment id | `ns-live-20261207` |
| Services | `storage` (default; the allowlist is storage, event_hubs, monitoring) |
| Code under test | branch `prp-66-operations-gates` at `10a11ec4` plus the scope fix below |

## Result

| Step | Outcome |
|---|---|
| Plan approved through `PlanApprovalStore` | yes |
| `dry_run` -> `apply` -> `verify` through the worker `DeployConnector` (real `HttpArmProvisioner`) | completed |
| Created | `Microsoft.Storage/storageAccounts/nsstnslive20261207`, ownership `created` |
| Verify read-back matched | `true` |
| Live check after the run (`az resource list -g rg-ns-prp66-apply`) | exactly the one storage account |

## Deviation: gate-script fix needed to finish the run

The first attempt (02:42Z) stopped before any Azure call with a `ValidationError` on the operator
identity scope: `derived_at` and `expires_at` came from `datetime.isoformat()` (`+00:00`) and the
identity-scope contract requires a `Z` suffix. Nothing was created. Fix: the payload moved to
`scope_payload()` with a `_utc_z()` formatter (whole seconds, `Z`), covered by
`tests/unit/gates/test_deploy_apply_live_scope.py`. No product code changed.

## Teardown

Removed by the guarded uninstall in PRP-66 item 4 (`uninstall-live-20261208T0244Z.md`): the
storage account, then the group. `az group exists -n rg-ns-prp66-apply` = `false`. No orphans; no
Defender-created resources appeared in the group.

## What this shows, and what it does not

It shows the PRP-55 apply path creating, and reading back, a real Azure resource from an approved
plan in Commercial. It does not exercise the API's apply endpoint (`NS_DEPLOY_APPLY_ENABLED`), the
Cosmos register store (the runner uses an in-memory register and does not export it), Event Hubs or
monitoring services, Government, or a production-shaped deployment.
