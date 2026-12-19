# Over-privilege findings and who could access

Status date: 2026-12-19. This runbook covers PRP-119: two advisory findings about entitlements an
agent never uses, the "who could" question on the data access page, and the policy rule that checks
the same entitlements. Everything here is built and tested against synthetic data only. No run
against a real tenant has happened: that is OPEN until the live identity collection (PRP-136).

Entitlements answer "what could this identity do". The data access page already answers "who did".
This feature puts the two side by side.

## What a finding means

Two recommendation kinds, both advisory and rule based (no score):

- `unused_entitlement`: an agent or other subject runs as an identity that is entitled to an asset
  or model deployment, and the subject has a usage signal for it, but no activity was observed in
  the window.
- `excess_write_entitlement`: the identity holds write or admin access to an asset that the subject
  only reads.

A finding is evidence for a human to review. It is not a statement that the entitlement is wrong.
The remediation (removing a role assignment, narrowing a scope) is the customer's action in their
own identity system. NeuroSphere does not change entitlements.

A finding appears only when all of these hold:

- the run-as identity has `collected` entitlements (not partial, failed or declared only);
- the subject has a usage signal for the target (a grounding source or a model deployment);
- the telemetry store had data for the subject in the window, so silence is real silence.

When the scan is truncated or the telemetry is missing, the rule reports partial coverage and
produces no finding. A partial scan never reads as "no over-privilege".

## Switching it on

The rules are off by default. Set these on the detections worker:

- `NS_WORKER_DETECT_OVER_PRIVILEGE=true` turns the two rules on.
- `NS_WORKER_DETECT_UNUSED_ENTITLEMENT_DAYS` is the window in days (1 to 365, default 30).

Telemetry evidence is limited by the hour-grain aggregate retention of 14 days. A 30-day window
therefore proves activity only for the last 14 days. A subject that was active only earlier can
produce a finding. Keep that in mind when choosing the window.

Tool and service subjects only have usage points once PRP-100 telemetry exists for them. MCP servers
and services have no usage signal, so they never produce these findings.

## Who could access

`POST /api/v1/catalog/access/could` (alias `/catalog/access/could`) needs `data.read`. The data
access page has a "Who could use this data" panel with two presets ("who could write personal
data" and "who could read restricted data"), a minimum access level and a plane filter.

Each row names the subject, the identity it runs as, the entitlement (grant kind, role, access,
plane), the asset, whether observed reads or writes show use in the window (`did`), and the ids of
the evidence edges. Scope comes from the caller's identity. A hidden or rejected usage edge does
not count as use. Entitlement and run-as edges cannot be hidden by a steward.

### Reading the coverage

Every answer carries a coverage block and is never "complete":

- identities by collection state (collected, partial, not collected, failed, declared only);
- subjects with no run-as identity on record;
- planes collected and when entitlements were last collected;
- a statement that permissions inside data services (database roles, row-level rules) are mostly
  not collected.

With no collected identity the answer is coverage and no rows. That is not the same as no one
having access. A truncated answer says which bound stopped it (`max_assets`, `max_rows`,
`max_edges` or `timeout_ms`).

## Policy rule

A governance policy can use the `identity_entitlement` rule: a violation when an in-scope subject
could reach data of a given sensitivity at or above an access level and its version is not
approved (or always, with `exception_only`). With `unused_for_days` it requires that no use was
observed. Any in-scope identity without collected entitlements makes the evaluation partial, so
nothing resolves on incomplete data.

## Open items

- Entitlement freshness uses the collection time recorded on each identity. The connector status
  freshness from PRP-117 is not wired yet.
- Live Graph and Azure Resource Manager collection is OPEN (PRP-136).
