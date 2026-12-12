# G01 live uninstall (#40): PASS

- Run at: 2026-12-08, about 02:44Z (2026-12-07 local), PRP-66 item 4, operator-approved in the
  session (the item 3 throwaway resource group only, cap USD 15 shared with item 3);
  `NS_LIVE_APPROVED=1` on each real-removal command only.
- Script: `infra/scripts/uninstall.py` with `ArmDeleter` and `ArmInventory` (real ARM DELETE and
  GET), `DefaultAzureCredential` (Azure CLI user). Azure Commercial, subscription tokenised as
  `sub-02b200b4cbb3`.
- Spend: cap USD 15 (with item 3). Actual cost not measured; the planted identity is free.
- Reports beside this file (tokenised): `uninstall-live-20261208T0244Z-dryrun-verify-live.json`,
  `uninstall-live-20261208T0244Z-removal.json`.

## Setup

| Field | Value |
|---|---|
| Resource group | `rg-ns-prp66-apply` (Limitlessdata - Main, eastus2), throwaway, from item 3 |
| NeuroSphere resource | `Microsoft.Storage/storageAccounts/nsstnslive20261207` (created by item 3) |
| Planted foreign resource | `Microsoft.ManagedIdentity/userAssignedIdentities/id-prp66-foreign`, created with `az identity create`, not in the register |
| Register export | built in `temp/` (never committed) from the item 3 result, because the PRP-55 runner keeps its register in memory: deployment `ns-live-20261207`, two rows, both `created` by `neurosphere`: the storage account and the resource group (the group is marked created so that the foreign-resource guard on a group delete is exercised; the runner itself never creates groups) |

## Runs

| # | Command | Exit | Outcome |
|---|---|---|---|
| 1 | `--export <register> --dry-run --verify-live` | 0 | storage account `removable`; group `untouched`: "live resource group contains resources not created by NeuroSphere: .../id-prp66-foreign" |
| 2 | `--export <register> --confirm ns-live-20261207` (planted resource present) | 1 | refused before the first delete: "resource group ... contains live resources not created by NeuroSphere: .../id-prp66-foreign". Nothing deleted; live check showed both resources still there |
| 3 | operator session deletes the planted identity (`az identity delete`), then the same command as run 2 | 0 | `deleted`: the storage account, then the group (groups last, re-verified against live contents before the delete) |

After run 3: `az group wait --deleted` returned, `az group exists -n rg-ns-prp66-apply` = `false`.
Nothing else in the subscription was touched; no orphans; no Defender-created resources appeared.

## Outcome against the criterion

PASS. Real ARM deletes ran in the throwaway group only, the planted foreign resource blocked the
group delete (run 2), and with it gone the register-recorded resources and the group were removed
(run 3).

## Findings (follow-up issue)

- Dry run and real removal disagree when a registered group holds a foreign resource: the
  `--verify-live` dry run reports the storage account as removable and leaves the group untouched,
  while the real removal refuses the whole run (by design, `remove()` verifies every group before
  the first delete). Safe, fail-closed, but the dry run over-promises.
- The real-removal report labels the group "live contents not verified (dry-run)" although the
  live run did verify it before deleting.
- `deploy_apply_live.py` does not export its register, so an uninstall after a live apply needs a
  hand-built export.

## What this does not show

The Cosmos register source (`--cosmos-database` path), reused or shared rows with consents,
dependents outside a group, Government, or a production-sized deployment.
