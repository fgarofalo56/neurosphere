# Hosted everything-on run, 2026-12-08, image 0.1.0-rc.7 (PRP-66 item 10)

**Outcome: PARTIAL.** The deploy succeeded and the signed-in walk ran end to end, but the
validator rejects this directory (`hosted_profile_evidence.py validate` reports 25 problems):
15 of 70 routes did not pass and the copilot question was denied. Nothing here claims a pass.

- Operator: the project owner (pseudonym `operator`), signed in with Entra MFA in a headed browser.
  The agent drove the walk and never saw a credential.
- Environment: the existing hosted demo resource group, Commercial cloud, data mode `real-tenant`,
  customer `limitlessdata`, `hostedProfile=everything-on`, `governanceProfile=north-star` (for item
  11b), copilot `approved_endpoint`, search `fixture`.
- Spend: cap USD 40 shared with item 11b (operator-approved 2026-12-07). Incremental resources: one
  Key Vault key and one blob container (cents); no SKU change. Actual: no invoiced figure yet; the
  budget alert stays on the resource group.

## What ran, in order

| Step | Result | Note |
|---|---|---|
| Release | done | v0.1.0-rc.7 cut from main (release PR 507), images signed, pulled anonymously (HTTP 200) |
| Preflight | ok, one expected failure | `subnet-empty`: the integration subnet is held by this deployment's own App Service plan (in-place upgrade) |
| Plan | PASS | what-if 166 changes: 67 modify, 2 create (the north-star key and content container), 0 delete; hash in `plan.json` |
| Deploy | Succeeded, script exit 1 | ARM deployment Succeeded; all three sites run 0.1.0-rc.7 (`image_match=True`). The script failed one bookkeeping step: the Cosmos mirror of the ownership register was refused (`ForbiddenError`: the operator holds no Cosmos data-plane role since the PRP-66 item 6 revoke). The local register copy was written |
| Grant model access | skipped | the API identity already holds the Foundry model role from the rc.6 run; no shared-resource change |
| Verify sources | FAIL | `sources.json`: all API reads 200, synthetic records 0 (PASS); `foundry` failing, gateway and billing not connected, Azure Monitor not configured |
| Sign-in | done | operator MFA, storage state kept under `temp/` (gitignored) |
| Navigation walk | 55 of 70 routes pass | see below |
| Image build | match | the served entry asset hash equals the hash in the 0.1.0-rc.7 frontend image (`build.json`, `image-build.json`) |

## Walk failures (15 routes)

| Cause | Routes | Reading |
|---|---|---|
| Empty page while the `foundry` source reports `failing` | `/`, `/catalog`, `/evaluations`, `/map/table`, `/quality`, `/recommendations` | One root cause: Foundry discovery is failing although the workers identity holds Foundry User on the named accounts. Diagnosis is a follow-up (the workers' console logs were not readable from the operator machine) |
| 403 on routes that need a role the admin does not hold | `/admin/audit`, `/audit`, `/compliance`, `/catalog/review-queue`, `/workspaces/{analyst,auditor,steward,viewer}` | The admin is not an auditor, reviewer or persona holder by design; the walk counts these 403s as unexplained. Follow-up: either the pages show an allowed reason or the walk expectations accept the role-gated answer |
| 503 from the quarantine read | `/admin/quarantine` | The quarantine reader is not configured on the hosted profile. Follow-up |

The copilot question ended in the panel's `denied` state (`copilot.json`), a permission refusal and
not a model error. Follow-up.

`/map` passed with data. Whether its agent and model nodes show live per-node metrics (PRP-66 item
5, second part) was not asserted by the walk and stays OPEN.

## Deviations

- Gate-script fix (allowed by PRP-66): `frontend/tests/hosted/hosted-nav-walk.spec.ts` lost every
  route result when a route failed, because Playwright restarts the worker after a failure and
  `afterAll` runs per worker. Results are now also kept in a run-scoped file in the OS temp
  directory and merged before `nav-walk.json` is written.
- `verify --api-host` must name the web host: the API site is private and its own host answers with
  the platform's 403 page from the operator machine. Runbook follow-up.
- The PRP lists `docs/evidence/hosted/live-*`; the validator requires `<date>-<tag>`, so this
  directory follows the validator.
