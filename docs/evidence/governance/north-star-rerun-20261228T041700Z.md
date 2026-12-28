# Hosted north-star rerun: FAIL at step S3 (enable capture), PRP-136 item 3

- Date: 2026-12-28 UTC. Environment: the hosted deployment, image 0.1.0-rc.16, Commercial, governance profile as deployed (policy plane on, capture configured, no capture policy).
- Cap: USD 30 incremental, set by the owner. Spend: USD 0 (no new resource; app settings and restarts only).
- Approval: owner, 2026-12-27. `NS_LIVE_APPROVED=1` was set for the seed only.
- Earlier run: `docs/evidence/north-star/2026-12-08-0.1.0-rc.7/` (PARTIAL, no checker identity). That directory is not edited here.
- Identities: the owner (pseudonym `operator`) and one throwaway test user (pseudonym `steward-b`). No webhook receiver was supplied, so step S6 was OPEN from the start.

## What ran

| Step | Result | Note |
|---|---|---|
| `north_star_seed.py` | exit 0 | domain, agent, agent version, data asset and policy already existed; channel and subscription skipped (no webhook) |
| Capture proposal by the owner | refused | prerequisite `actor_permission`: the maker does not hold `action.execute` on the domain |
| Capture proposal by `steward-b`, first try | refused | prerequisite `target_dry_run`: `worker_scope_unavailable` |
| Capture proposal by `steward-b`, after the fixes below | `awaiting_approval` | all five prerequisites passed |
| Approval by the owner, first try | 403 | `reviewer_not_authorized` |
| Approval by the owner, after the fix below | 200, intent `executing` | decision recorded, review item approved |
| Executor apply | failed | audit record: `phase=applying.reason=worker_scope_denied` |
| After the failed apply | intent never left `executing` | the executor logged "resuming after a possible apply" about three times a second for twelve minutes, across one worker restart, until the `actions` role was removed |

Capture was never enabled. Steps S3 (captured) to S10 did not run. No trail, steps or deliveries file exists, so `north_star_evidence.py validate` was not run on anything.

## Defects observed (follow-ups drafted, not filed)

1. Roles that come from the Entra role mapping or from the deployment-owner setting are honoured at the API edge but not by the executor. The maker recheck and the reviewer check read the policy store only, where such a person has no row. On hosted, the owner could be neither maker nor approver.
2. An administrator cannot add their own policy-store row (`self_modification_forbidden`, a sound rule), and the hosted deployment has one administrator. There is no documented bootstrap for a person's row on hosted.
3. `NS_WORKER_OBJECT_ID` is set on the workers site but not on the API site, so every platform-control dry run on hosted ends `worker_scope_unavailable`. No capture or policy change could ever be proposed on hosted as deployed.
4. The executor applies platform-control changes only when the worker holds `catalog.curate` in the domain. The worker bootstrap grants `viewer`. The dry run on the API does not check this, so the proposal validates and then fails at apply.
5. After an apply that fails with a refusal, the intent stays `executing` and the executor retries it with no delay and no end. Raising the worker's role and restarting the workers did not end it. This is the most serious finding: one refused apply turned into a permanent hot loop against the store.
6. The runbook does not say that the seeding operator, the maker and the approver each need a policy-store row on the test domain, or that the worker needs `domain_steward` there.

## Changes made to the hosted deployment for this run

- `NS_WORKER_OBJECT_ID` copied from the workers site to the API site; API restarted once.
- Policy-store rows on the test domain only: the worker (`viewer`, then `domain_steward`), `steward-b` (`domain_steward`), the owner (`domain_steward`, added by `steward-b`).
- `steward-b` was given the `admin` app role for the run, by the owner's decision, so that a second administrator could add the owner's row.
- The `actions` worker role was removed to stop the loop. Approved actions do not execute on hosted until it is restored, and restoring it restarts the loop while the stuck intent exists.

## Still open on the deployment

- One `capture_policy_change` intent stuck in `executing` on the test domain. No API ends it.
- The teardown script was not run: the seeded objects stay for a rerun after the defects are fixed.

## What closes this item

Fixes for defects 3, 4 and 5 in a release deployed to hosted, a decision on defect 1 (mapped roles in the executor, or a documented bootstrap), then the runbook from step 2 with two human identities and a webhook receiver.

The hosted criterion of PRP-109 stays OPEN. Government: OPEN, no run.
