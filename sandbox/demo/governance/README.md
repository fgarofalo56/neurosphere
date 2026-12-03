# North-star governance demo world (PRP-109 item 1)

Synthetic only. This package is the cast for the governance north-star scenario: an agent version
is registered and approved, its interactions are captured and classified, a policy flags a
violation, the owner is notified, and the fix goes through maker-checker approval. It sits on top
of the PRP-71 demo world (`make demo-up`) and adds nothing to `sandbox/demo/` itself.

## Stable ids

Cloud `commercial`, customer `synthco`, ids as `<cloud>:<customer>:sandbox:<type>:<slug>`
(`world.ids` is the machine-readable copy; a test keeps this table equal to it).

| Role | Id |
|---|---|
| Domain (from the PRP-71 world) | `commercial:synthco:sandbox:domain:support` |
| Agent | `commercial:synthco:sandbox:agent:north-star-assistant` |
| Agent version (DRAFT, no approval) | `commercial:synthco:sandbox:agent_version:north-star-assistant-v1` |
| Data asset (`sensitivity_categories: [pii]`) | `commercial:synthco:sandbox:grounding_source:north-star-claims-store` |
| Governance policy (draft, mode `audit`) | `north-star-pii-in-prompts` |
| Capture policy (body in state `proposed`) | `north-star-capture` |
| Notification channel (`local_sink`) | `north-star-sink` |
| Subscription (`domain_steward`, `policy_violation_opened`) | `north-star-steward-violations` |
| Sink URL (compose service, never localhost) | `http://notification-sink:8099/deliveries` |
| Ingest source the demo traffic arrives on | `dev-source` |

Why the `support` domain: the agent is a claims-correspondence assistant, and the demo world's
support domain already holds the personal-data assets (customer records) the data-sensitivity rule
is about. The external agent id the telemetry carries is `ext-north-star-assistant`.

## What each piece is

- `world.py` builds every body offline and deterministically (two builds are byte-identical) and
  validates each against the PRP-99 contract models.
- The policy has two rules: a `content_rule` on `us_ssn` and `email_address` (counted from
  interaction metadata, never content) and a `data_sensitivity_access` rule for `pii`. It is seeded
  as a DRAFT: publishing is an approved action (item 4).
- The capture policy is NEVER seeded active, and the seed does not write it. Item 4 proposes it
  through a `capture_policy_change` action and a second steward approves the activation. The body in
  `world.capture_policy` is what that action carries.
- `interactions.py` generates CloudEvents telemetry items for `POST /api/v1/ingest/events`
  (`application/cloudevents-batch+json`): a `model_call` of the agent in the `support` domain with
  `prompt` and `response` body fields. The prompt holds a synthetic US SSN and an email address; the
  response echoes the email and leaks a credential-shaped string. All three are generated at
  runtime from a seed; nothing identifier- or credential-shaped is a literal in this folder (a test
  proves each generated value is detected by the default detector set and no committed line is).
  Deviation: the PRP names PRP-101's corpus generator, but it lives in a test package product code
  must not import, so this module mirrors its construction.
- `seed.py` applies the world through public API routes only (catalog entities, the policy draft
  route, the admin notification routes and the system settings route) as the signed-in operator,
  refuses unless `NS_ENV=local` is set explicitly and the API URL is a loopback IP, and is
  idempotent (`exists` on a second run). The operator sign-in comes from `--token-file`, `NS_DEMO_CHECK_TOKEN_FILE`,
  `NS_STAND_IN_TOKEN_FILE`, else `az account get-access-token` (as `make demo-check`).
- `sink/server.py` is a stdlib-only HTTP receiver: every POST becomes one JSON file in a volume
  (authorization-bearing headers are dropped first); `GET /deliveries` lists them, `GET /healthz`
  answers `ok`.
- `keyfile.py` creates the local 32-byte interaction key file under `temp/` (never overwritten).

## Make targets

Needs the `make demo-up` exports (`NS_ENTRA_TENANT_ID`, `NS_ENTRA_CLIENT_ID`) and
`OPERATOR_OID=<your Entra object id>`; run `az login` first.

- `make north-star-up OPERATOR_OID=...`: creates the key file, starts the sink (compose profile
  `governance`), runs `demo-up` with `NS_GOVPOLICY_ENABLED=true`, `NS_PLATFORM_CONTROL_ENABLED=true`
  and `NS_INTERACTION_LOCAL_KEY_FILE` pointing at the read-only key mount, seeds the world, and
  restarts the api and workers so stored settings apply. The worker roles `policy_eval`,
  `notifications` and `actions` are already part of `NS_WORKER_ROLES=all`.
- `make north-star-check`: the sink answers on `127.0.0.1:8099` and every seeded id answers through
  the API.
- `make north-star-down`: stops the app and the sink and drops the delivery volume.

## Known constraint (blocks the full local demo; reported to the orchestrator)

The system settings route (`PUT /api/v1/admin/system/settings/{key}`) accepts only its six original
keys. The `notifications` setting (the egress allow-list a channel needs: creating a channel answers
409 `notifications_not_configured` without it) and the `interaction_capture` setting (capture stays
`setting_off` without it) therefore cannot be stored through any public route yet, and the seed will
not write the store directly. Until a route accepts them, `seed` reports those two items, the
channel and the subscription as `blocked` and exits 4, so `make north-star-up` fails loudly after
the stack is up instead of claiming a ready demo. The bodies are already in the world
(`notifications_setting`, `interaction_capture_setting`) for the day a route accepts them.
