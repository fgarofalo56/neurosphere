# North-star demo: the governance definition of done

This page lets a presenter run the NeuroSphere governance north-star scenario on a laptop in
under 15 minutes, starting from a clean checkout. Everything in it is synthetic. Nothing here
was run to write it: the screens and calls below come from the code and the PRP-109 design, so
treat the first rehearsal as the proof.

## What this demonstrates

One chain, ten steps, one violation, one audit trail:

1. S1 an agent version is registered (draft).
2. S2 a second person approves it.
3. S3 its interactions are captured under a capture policy that was itself approved.
4. S4 each captured interaction is classified (structured identifiers found, content never shown).
5. S5 a policy opens a violation whose evidence names those interactions.
6. S6 the owner is notified (a delivery reaches the local sink).
7. S7 the owner proposes the fix: suspend the agent version.
8. S8 a second person approves the fix.
9. S9 the platform executes the suspension and reads it back (`verified: true`).
10. S10 the violation is resolved, pointing at that fix.

The governance trail then lists the ten steps with audit ids and says whether the audit hash
chain over them verifies.

```mermaid
flowchart LR
    S1[S1 register] --> S2[S2 approve]
    S2 --> S3[S3 capture]
    S3 --> S4[S4 classify]
    S4 --> S5[S5 violation]
    S5 --> S6[S6 notify]
    S5 --> S7[S7 propose fix]
    S7 --> S8[S8 approve fix]
    S8 --> S9[S9 execute and verify]
    S9 --> S10[S10 resolved]
    S10 --> T[Governance trail]
```

## Who acts, and why self-approval is refused

| Actor | Role in the demo |
|---|---|
| Steward A | the maker: registers, proposes, confirms |
| Steward B | the checker: approves what A proposed |
| Auditor | reads the governance trail (needs `audit.read`) |
| Investigator | optional: reads redacted content under a purpose code |

Maker-checker is enforced by the action executor, not by the page. Every governed change (agent
version approval, capture policy change, suspension, policy publish) is an action intent. The
person who drafted an intent cannot approve it, and the approver must hold `action.approve`;
admins do not hold it and do not approve these. Show it once: have steward A try to approve their
own request and let it be refused, then switch to steward B. Buttons, chat and MCP all go through
the same executor, so the API calls below are the same path as the screens.

## Prerequisites

- Docker running, plus `uv`, Node with `pnpm`, and `make`. Use `python`, never `python3`.
- An Entra app registration for the demo, exported as for `make demo-up`: `NS_ENTRA_TENANT_ID=<tenant-id>`
  and `NS_ENTRA_CLIENT_ID=<client-id>`.
- `az login`, and your Entra object id as `OPERATOR_OID=<your-object-id>` (the seed signs in as that
  operator to write the world through public APIs).
- Two signed-in identities that hold a steward role (A and B), plus one auditor. They can be
  browser profiles for different demo users.
- Emulators only; no paid cloud calls. Run `uv sync && pnpm install` once.

## Bring-up (about 5 minutes)

```bash
make north-star-up OPERATOR_OID=<your-object-id>
make north-star-check
```

`north-star-up` creates a local interaction key file under `temp/north-star/`, starts the local
notification sink, brings up the demo world, seeds the governance world through the API and
restarts the api and workers so stored settings apply. `north-star-check` confirms the sink
answers on `127.0.0.1:8099` and every seeded id answers through the API. The seed refuses to run
unless `NS_ENV=local` and the API URL is a loopback address.

What is seeded, in the demo `support` domain: the agent `north-star-assistant` with a draft agent
version `north-star-assistant-v1` (no approval), a data asset marked as holding personal data, the
draft policy `north-star-pii-in-prompts` (mode `audit`, flags SSN and e-mail identifiers), the
capture policy `north-star-capture` in state `proposed`, the channel `north-star-sink` and a
`domain_steward` subscription. The full id table is in `sandbox/demo/governance/README.md`.

Capture is deliberately not on yet.

## Turning capture on (about 3 minutes)

Capture is off everywhere by default and is never seeded active. Two things turn it on:

1. The `interaction_capture` and `notifications` system settings, stored by the operator through
   `PUT /api/v1/admin/system/settings/interaction_capture` and
   `PUT /api/v1/admin/system/settings/notifications` (the seed already did this locally; show the
   call, not a token).
2. A `capture_policy_change` action: steward A proposes activating `north-star-capture`, steward B
   approves it. The policy is scoped to the synthetic demo domain and source only.

Also publish the draft policy before sending traffic: steward A drafts the publish from the policy
page (`/governance/policy?...`, or `POST /api/v1/governance/policy/domains/{domain}/policies/{policy_id}/publish`),
steward B approves it in the review queue. Publishing returns an action intent; no route writes
the published state directly.

The capture-policy proposal has no screen yet. Use the API: steward A calls
`POST /api/v1/actions/domains/{domain}/intents` with `action_kind: capture_policy_change`, then
`.../intents/{intent_id}/validate`, `.../confirmation` and `.../confirm`. Steward B opens the
review item (`/review/item?item_id=...&domain_id=...`) and approves. Then send the synthetic
prompts (the generator in `sandbox/demo/governance/interactions.py` builds CloudEvents for
`POST /api/v1/ingest/events`; the SSN, e-mail and credential-shaped values are generated at run
time, never committed).

## The ten steps (about 6 minutes)

Replace `{domain}` with the demo domain slug and ids with the ones on screen. All calls need the
signed-in bearer token of the actor named; none is shown here.

| Step | Actor | Screen | API call |
|---|---|---|---|
| S1 register | steward A | the catalog entity page for the agent version, `/catalog/entity?...` (agent approval panel shows a draft, nothing stored) | `GET /api/v1/catalog/approvals/domains/{domain}/agent-versions/{entity_id}` shows the status; then `POST .../agent-versions/{entity_id}/submit` |
| S2 approve | steward B | the review item for that intent, `/review/item?item_id=...&domain_id=...`, then back on the entity page the panel reads "Stored approval: approved" | `POST /api/v1/review/domains/{domain}/items/{item_id}/decisions`; the executor reads back `approval.state: approved` |
| S3 capture | system | the capture status under admin, and the interactions list `/interactions` (metadata only) | `GET /api/v1/admin/interactions/capture-status`, `GET /api/v1/domains/{domain_id}/interactions` |
| S4 classify | system | the interaction detail, showing found categories and counts, never content | `GET /api/v1/domains/{domain_id}/interactions/{interaction_id}` |
| S5 violation | system | `/governance/violations`, then `/governance/violation?...` | `GET /api/v1/governance/policy/domains/{domain}/violations`, then `.../violations/{violation_id}` |
| S6 notify | system | no screen; open the sink list (next section) | `GET /api/v1/admin/notifications/deliveries` |
| S7 propose fix | steward A | the agent version's approval panel on `/catalog/entity?...`: "Suspend agent version", with the violation id as evidence | `POST /api/v1/catalog/approvals/domains/{domain}/agent-versions/{entity_id}/suspend` with `evidence` naming the violation |
| S8 approve fix | steward B | the review item page, `/review/item?...` | `POST /api/v1/review/domains/{domain}/items/{item_id}/decisions` |
| S9 execute and verify | system | `/actions/detail?...` shows the intent succeeded and `verified: true` | `GET /api/v1/actions/domains/{domain}/intents/{intent_id}` (read-back `approval.state: suspended`) |
| S10 resolved | system | the violation page now shows resolved, with the intent id | `GET /api/v1/governance/policy/domains/{domain}/violations/{violation_id}` |

Talking points per step:

- S1 and S2: show the self-approval refusal, then the checker approving. Approval is read back from
  the store, not assumed.
- S3 and S4: only structured identifiers (SSN, e-mail, a credential-shaped string) are detected.
  Prompts are redacted before they are stored; the raw values never reach the event stream, the
  audit log or the API. The investigator's audited content read returns placeholders such as
  `[[ns-redacted:us_ssn]]` and its audit record carries a purpose code and no content:
  `POST /api/v1/domains/{domain_id}/interactions/{interaction_id}/content-reads`.
- S5: the violation's evidence names interaction ids and counts, not text.
- S7 and S9: the fix is a real suspension. The executor reads it back; it does not edit catalog
  metadata and call that a model swap.

## Where the sink shows the delivery

The local notification sink is a small receiver on the compose network, bound to loopback for the
demo. Open `http://127.0.0.1:8099/deliveries` (a `GET`, no sign-in, loopback only) to see one JSON
record per delivery for the `policy_violation_opened` event. Authorization headers are dropped before
anything is written. `GET /healthz` answers `ok`. The channel kind `local_sink` is local-only; a
hosted deployment uses an operator-supplied webhook instead.

## The governance trail (about 1 minute)

As the auditor, open `/governance/trail?violation_id=...` (also reachable from the violation page,
under Related). API: `GET /api/v1/governance/trail?violation_id=<id>`. It needs `audit.read` on the
violation's domain; a caller without it gets 403 and an out-of-scope id gets 404.

The response lists the ten steps with status (`present`, `missing` or `failed`), time, audit ids,
the actor pseudonym and links to the source objects. A step that did not happen shows as `missing`;
nothing is synthesized to look complete. `complete: true` means all ten are present.
`chain_verified: true` means the audit records the trail gathered were checked with the audit hash
chain verifier and every record links to the previous one without a gap or edit. It proves the
included segment is intact, not that nothing outside it exists. Reading the trail is itself audited
(`governance.trail_read`).

## Alternative: an exception instead of the fix

The fix above suspends the agent version. The other legitimate outcome is an exception. From the
violation page, a requester asks for a policy exception
(`POST /api/v1/governance/policy/domains/{domain}/violations/{violation_id}/exception-requests`),
which opens a HITL `policy_exception` review item. A reviewer decides it with an SLA timer; the
decision is immutable and audited. Show this as a short aside only; the scripted scenario is the
suspension.

## What is synthetic, and what is not claimed

Synthetic: the demo domain and agent, every identifier and credential-shaped string (generated at
run time from a seed, never committed), the users, and the local sink. No production or customer
data is used, and the seed refuses to run outside a local loopback API.

Not claimed:

- No FedRAMP authorization, ATO or compliance parity. Availability, feature maturity and
  authorization are separate gates.
- No Microsoft Purview parity.
- No blocking or DLP inside third-party SaaS, endpoints or browsers. NeuroSphere governs what flows
  through its own capture edge.
- Detection is structured identifiers only. It does not find names or free-text personal data.
- The hosted run is OPEN until an operator runs it. The hosted path (two signed-in stewards, an
  auditor, an operator webhook) is described in `docs/evidence/north-star/README.md`; until a
  validated evidence directory exists there, nothing says it passed.
- Copilot and MCP see metadata and findings only, never captured content.

## Known gaps found during PRP-109

- No screen proposes a `capture_policy_change`: use the API as shown, with B approving in the UI.
- The violation page has no "Propose suspension" button. Suspend from the agent approval panel and
  put the violation id in the evidence so the trail and the resolver can link them.
- OTLP events carry no agent id; use the ingest events route the generator targets so captured
  interactions name the agent.
- Concurrent captures in one ingest batch can race on the domain audit chain (defect D4). A fix is
  in progress as PRP-109 item 4d at the time of writing; if a capture is dropped during the
  demo, re-send the prompts one at a time.
- The settings UI does not list `interaction_capture` or `notifications` yet; use the API.

## Teardown

```bash
make north-star-down
```

This stops the app and the sink and drops the delivery volume. The key file under
`temp/north-star/` is gitignored; delete it if you want a clean slate. For a hosted run, remove
the test objects with `scripts/gates/north_star_teardown.py` (it lists what cannot be removed:
audit records, action intents and captured interactions until retention).

## Rough timing

| Section | Minutes |
|---|---|
| Bring-up and check | 5 (mostly waiting for containers) |
| Capture on and policy publish | 3 |
| Steps S1 to S10 | 6 |
| Trail and sink | 1 |
| Total | about 15 (spend the buffer on the self-approval refusal and the exception aside) |
