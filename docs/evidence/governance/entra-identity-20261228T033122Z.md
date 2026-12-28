# Entra entitlement read, live: FAIL, PRP-136 item 7

- Date: 2026-12-28 UTC. Environment: the hosted deployment, image 0.1.0-rc.16, Commercial.
- Cap: USD 0. Spend: USD 0 (read only).
- Approval: owner, 2026-12-27. PRP-118 ships no `live_check.py`; the read ran through the connector runner.
- Settings: delegated grants on, directory roles off (`RoleManagement.Read.Directory` was not granted), no ARM scopes.

## What ran

| Attempt | Identity | Result |
|---|---|---|
| 1, 03:19Z | workers' system-assigned identity | coverage `degraded`, reason `revocation_unavailable`, no success recorded |
| 2, 03:31Z | user-assigned identity holding `Application.Read.All` and `Directory.Read.All` | coverage `degraded`, reason `policy_store_unavailable`, no success recorded |

No entitlement was read. No signal returned data.

## Observed behaviour

Both runs started within a minute of a worker restart, which is the only way to make the runner load a new config, and both stopped on a store the worker could not reach yet (the revocation check, then the policy store). The two other connectors started at the same moment and ran, because they do not read those stores first. The runner then treats the failed run as done: the next run is due after the full interval (six hours by default), not after a short retry. So on this deployment a new Entra identity config fails its first run and stays failed for hours.

Attempt 1 would also have failed on the hosted identity defect described in `m365-copilot-20261228T033122Z.md`; it did not get that far.

Not examined, because no run got to Graph: nesting, `servicePrincipalType` for managed identities, paging, throttling. No run-as identity was declared for the run, so a successful run would have read nothing either.

## Follow-ups (drafted, not filed)

- Connector runner: a run that fails on an unavailable dependency should retry with the short backoff, and the first run after start should wait for the stores.
- Hosted identity defect (shared with items 10 and 14).
- A way to run one config now, without a worker restart.

## Teardown

The config, the user-assigned identity and its permissions were removed at close-out on 2026-12-28 (listed in the PRP's completion note). Government: OPEN, no run.
