# Hosted north-star run, 2026-12-08, image 0.1.0-rc.7 (PRP-66 item 11b)

**Outcome: PARTIAL.** The north-star governance profile is deployed and ready, and the dedicated
`north-star-acceptance` domain is seeded. The ten-step governance chain was **not** driven: it
needs a second steward (the checker) and only one human identity exists in the tenant. The hosted
criterion of PRP-109 stays OPEN. `trail.json`, `steps.json` and `deliveries.json` are absent
because the spec that writes them did not run, so `north_star_evidence.py validate` reports this
directory as incomplete. That is correct.

- Operator: the project owner (pseudonym `operator`). For this run the operator's own Entra account
  held `admin`, `domain_steward` and `security_auditor` (app roles assigned 2026-12-08 for the seed,
  to be revoked at close-out).
- Environment: the hosted demo deployment of PRP-66 item 10 (`hostedProfile=everything-on`,
  `governanceProfile=north-star`, data mode `real-tenant`), synthetic prompts only, capture off.
- Spend: within the USD 40 cap shared with item 10; no resources beyond item 10's key and container.

## Steps

| Step | Result | Note |
|---|---|---|
| Deploy with `governanceProfile=north-star` | done | item 10's deploy; plan created the interaction key and the content container |
| Readiness (`readiness.json`) | PASS | deployment outputs, key-wrap, capture, policy evaluation, notification, workers running. The pipeline job has never run (no federated credential), so its read-only checks were run from the operator machine with the same logic |
| Seed (`north_star_seed.py`) | PASS | domain and policy existed, agent, agent version and data asset created. The channel was skipped (no webhook reference), so scenario step S6 (notified) is OPEN |
| Capture setting, synthetic prompts | not run | capture only turns on through an approved `capture_policy_change`, which needs the checker |
| Signed-in spec (`playwright.md`) | not run | needs steward A, steward B and an auditor as three identities |
| Teardown | not run | the seeded objects stay for the re-run PRP-136 owns; `north_star_teardown.py` lists and retires them |

## What closes it

A second human identity in the tenant to act as steward B, then the runbook from step 2 (store the
capture setting, send the synthetic prompts, sign in three identities, run the spec, validate with
`--require-complete`). An operator webhook reference closes S6.

## Deviations

- Gate-script fix: `north_star_seed.py` created catalog entities only after a 404 lookup, but the
  catalog answers 403 for a missing id (no existence oracle), so the seed could never create them.
  It now tries the create after a 403 lookup; a 409 means the entity exists and a refused create
  still fails the run. `north_star_teardown.py` records a 403 lookup as absent with the reason.
- Runbook gap: the seed needs `catalog.curate`, which `admin` does not hold, so the operator who
  seeds must also hold `domain_steward`. The runbook says "the operator token" without that.
