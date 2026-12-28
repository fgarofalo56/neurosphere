# Interaction audit: encrypted content store

Status date: 2026-11-25. This runbook covers where opt-in captured interaction content rests
(PRP-102) and how the ingest edge captures it (PRP-103, see "Capture at the ingest edge"
below). The explorer (PRP-104) is covered in "Interaction explorer, audited content reads and
export" at the end.
Nothing in this runbook makes the product capture content: capture stays off by default, and the
store refuses every write until the customer retention policy opts in.

## What exists after PRP-102

| Piece | Where | State |
|---|---|---|
| Envelope encryption | `neurosphere_core.crypto` | Built, tested with a fake Key Vault and the local key |
| Interaction store (index plus encrypted content) | `neurosphere_core.interactions` | Built; called only by the capture pipeline (PRP-103) |
| Lifecycle data class `interaction_content` | `neurosphere_core.interactions.lifecycle_delete`, `build_targets` | Built; the worker registers it when the interaction index and content container are configured (PRP-103) |
| Capture policy store, matcher, capture pipeline | `neurosphere_core.interactions` (`policy`, `policy_store`, `capture`) | Built (PRP-103) |
| Ingest-edge capture and component `interaction_capture` | `neurosphere_api.ingest.capture`, `runtime/builders/interactions.py` | Built; off by default (PRP-103) |
| Turning the deployment switch on | `interaction_capture` stored setting | Not loadable yet: the key is still pending in core, so every deployment reports `setting_off` until PRP-108/109 |
| Executing `capture_policy_change` (propose, approve, activate) | PRP-108 | Planned; until then a policy exists only through the `NS_ENV=local` seed |
| Cosmos containers | `interaction_index`, `interaction_capture_policies`, `policy_definitions`, `policy_violations`, `policy_exceptions`, `notification_outbox` | Declared in the registry and the IaC export; empty |
| Hosted Key Vault key, role assignment, content blob container | PRP-109 | OPEN |
| Live wrap and unwrap against a real vault | PRP-136 (`NS_LIVE_APPROVED=1`) | OPEN |

## Why capture is impossible until a policy opts in

Two independent gates must both be open before a single byte of content is stored:

1. The customer retention policy (`NS_LIFECYCLE_POLICY_FILE` or `NS_LIFECYCLE_POLICY_JSON`, see the lifecycle runbook) sets
   `retain_prompt_response_bodies: true` AND has a rule for the data class `interaction_content`.
   No policy, an invalid policy, the opt-in set to false, or no such rule refuses every write with
   `content_retention_not_enabled`. The refusal is counted on `ns.interactions.store.refusals`
   (attribute `ns.reason`); content is never logged.
2. An approved capture policy exists for the domain and source (PRP-103), and the deployment
   switch is on. See "Capture at the ingest edge" for every gate and its reason code.

Sample retention policy rule (the 90-day default chosen by the owner, GD-5):

```json
{
  "policy_version": "records-2026-2",
  "retain_prompt_response_bodies": true,
  "rules": [
    {"data_class": "interaction_content", "min_retention_days": 0, "max_retention_days": 90}
  ]
}
```

A real policy also lists every other data class it governs; one `data_class` may appear once.

## Capture at the ingest edge

PRP-103 adds a seventh path beside the six metadata-only guards. In every case other than the
one below, the ingest edge behaves exactly as before: bodies are dropped by key name and nothing
is kept.

### When content is captured

Only when every gate holds, checked in this order. The first gate that fails is the off reason
shown on `GET /api/v1/admin/interactions/capture-status` and on the `interaction_capture`
readiness component (which is optional and never blocks readiness):

| Order | Reason code | Meaning |
|---|---|---|
| 1 | `setting_off` | The `interaction_capture` stored setting is absent or `enabled: false` (read at restart) |
| 2 | `retention_not_enabled` | The retention policy does not opt in to bodies (see above) |
| 3 | `policy_limit_exceeded` | More than 500 capture policies for the customer; capture fails closed |
| 4 | `no_policy` | No capture policy exists |
| 5 | `not_approved` | No policy is `active` with an approving audit id |
| 6 | `source_mismatch` | The producer's registered source is not in the policy |
| 7 | `domain_missing` | The event has no `domain_id` (never captured) |
| 8 | `domain_mismatch` | The event's domain is not the policy's domain |
| 9 | `not_sampled` | Deterministic sampling by event id left this event out |

Configuration reasons reported instead of a gate when the builder cannot start capture include
`key_vault_not_configured`, `key_host_refused`, `blob_not_configured`, `cosmos_unconfigured`,
`local_key_not_allowed`, `capture_env_invalid`, `policy_store_unavailable` (also a policy read
that takes longer than 15 seconds) and `startup_pending`. Ingest keeps serving in every case.

OTLP spans are captured only when the producer names its domain in the resource attribute
`neurosphere.domain_id` (PRP-111, see "OTLP tool parts" below). A span without that attribute,
or with a value the edge does not stamp, has no `domain_id` at the edge and stays
`domain_missing`: the domain the workers resolve later is never used for capture.

### Capture sources

PRP-111 adds three sources. All of them end in the capture path above, all are off by default,
and none captures anything without an approved capture policy for the producer's registered
source and the event's domain. Facts below were read on 2026-12-15.

| Source | What it reads | Verified | Fallback |
|---|---|---|---|
| Agent SDK | Parts the agent passes to the opt-in capture call | Not a vendor fact | none needed |
| OTLP tool parts | Span attributes `gen_ai.tool.call.arguments` (to `tool_input`) and `gen_ai.tool.call.result` (to `tool_output`) | CONFIRMED in the [OpenTelemetry GenAI execute-tool span](https://github.com/open-telemetry/semantic-conventions-genai/blob/54ea08dbdb3a1541bbfe346ee14037eb75b71b65/docs/gen-ai/execute-tool.md). Both are Opt-In, of any value type, at Development stability, so they may be renamed | An attribute under any other name is ignored |
| Gateway log | `RequestMessages` (to `prompt`) and `ResponseMessages` (to `response`) of `ApiManagementGatewayLlmLog` | CONFIRMED in the [table reference](https://learn.microsoft.com/azure/azure-monitor/reference/tables/apimanagementgatewayllmlog) and the [LLM logging page](https://learn.microsoft.com/azure/api-management/api-management-howto-llm-logs). Message logging must be enabled per API; messages over 32 KB are split into numbered chunks, at most 2 MB each way | Without message logging, events carry no content |

Government: no page read states that generative AI gateway logs are available in Azure
Government, so the gateway source reports `not_supported` there. The full record, with the
facts still OPEN, is in `connectors/reference/azure-monitor/README.md`, "Verified sources".

Every source needs the gates in "When content is captured" (the `interaction_capture` setting,
the retention opt-in and an approved capture policy whose `source_ids` include the producer's
registered source and whose domain is the event's domain). Turning a source on below only
lets it offer content; the policy decides whether anything is stored.

#### Agent SDK

Off by default. The agent application opts in, in code (`CaptureOptions(enabled=True, ...)`)
or with the environment:

| Variable | Default | Meaning |
|---|---|---|
| `NS_AGENT_CAPTURE_ENABLED` | `false` | Only the word `true` (any case) opts in |
| `NS_AGENT_CAPTURE_DOMAIN_ID` | not set | The domain the agent's content belongs to; without it nothing is sent |

Before sending, the SDK asks the edge for the capture scope, sends only the parts both its
options and the policy allow, and replaces credentials with placeholders in the agent process.
With capture off it makes no network call. The developer steps are in the
[quickstart, "Opt-in interaction capture"](../connectors/quickstart.md#7-opt-in-interaction-capture).
The SDK's own counters are `capture.sent`, `capture.skipped_no_policy`,
`capture.redacted_credentials` and `capture.failed`. Independently of capture, the SDK drops
tool call arguments and results from the spans it exports and counts them, so they never
arrive unredacted on the OTLP route.

#### OTLP tool parts

Two span attributes become parts on the existing OTLP traces route:
`gen_ai.tool.call.arguments` becomes `tool_input` and `gen_ai.tool.call.result` becomes
`tool_output`. They are never put on the published event. A span is captured only when its
OTLP resource carries `neurosphere.domain_id` with a canonical domain id
(`<cloud>:<customer>:...:domain:<name>`) whose cloud and customer are the producer's own. Any
other value is not stamped and is counted in the request's `dropped_fields` as
`neurosphere.domain_id:invalid` or `neurosphere.domain_id:foreign`; the span is still accepted
and nothing of it is captured. A span attribute with that name is ignored. Nothing needs to be
turned on at the producer beyond setting the resource attribute and emitting the tool
attributes.

#### Gateway log

The gateway poller worker reads APIM message content only when all of these hold:

1. APIM logs messages for the API: the diagnostic setting category "Logs related to generative
   AI gateway" and, per API, "Log LLM messages" with prompts and completions. Without it the
   message columns are empty and events go without content.
2. `NS_GATEWAY_POLL_CAPTURE_ENABLED=true` on the worker (default `false`).
3. The edge's capture-scope answer for the poller's source and the gateway's domain allows
   `prompt` or `response`.
4. The gateway is in Azure Commercial.

| Variable | Default | Bounds | Meaning |
|---|---|---|---|
| `NS_GATEWAY_POLL_CAPTURE_ENABLED` | `false` | | The operator switch; off means no scope request and no content query |
| `NS_GATEWAY_POLL_CAPTURE_POSTS_PER_SECOND` | `10` | above 0, at most 20 | Pace of content posts across every gateway of a tick (half the edge's default per-producer rate) |
| `NS_GATEWAY_POLL_CAPTURE_TICK_DEADLINE_SECONDS` | `120` | above 0, at most 900 | After this long in a tick, the remaining exchanges are sent as metadata only |
| `NS_GATEWAY_POLL_CAPTURE_POST_TIMEOUT_SECONDS` | `10` | above 0, at most 30 | One content post is abandoned after this and its event sent as metadata only |
| `NS_GATEWAY_POLL_CAPTURE_EDGE_MARGIN_SECONDS` | `60` | 0 to 900 | An exchange this close to either end of the polled window is sent with every part marked truncated |

The first 429 on a content post stops content for the rest of the tick. With capture on, a
telemetry batch refused with 429 waits its `Retry-After` and is retried a bounded number of
times. With capture off the poller behaves as before PRP-111.

A poller configured on the admin connector page also reads `NS_GATEWAY_POLL_CAPTURE_ENABLED`
from the worker environment: it is the only variable such a poller reads, and it cannot be
saved from the admin page (a stored value is refused with 422). The pacing, deadline, timeout
and margin settings are not admin settings either, so an admin-configured poller uses their
defaults.

The poller redacts credentials in the worker before each post and sends each exchange's
content once, through the content route. Content is held in memory for that post only; it is
never written to the registration, the watermark, a log line or an exception.

#### Producer routes

Both routes are producer-authenticated and POST-only, under `/api/v1/ingest` and the deprecated
`/v1/ingest` alias, with the same 401, 403 (cloud mismatch) and 429 (per-producer rate limit)
as the other ingest routes.

| Route | Body | Answer |
|---|---|---|
| `POST /api/v1/ingest/capture-scope` | `domain_id`, and `source_id` (one of the caller's own sources; required when the credential covers more than one) | `allowed`, `parts`, `max_part_chars` (0 when not allowed; 8192 when the policy sets no cap), `capture_policy_version`, `cache_ttl_seconds` (60) |
| `POST /api/v1/ingest/interactions` | `event` (one telemetry CloudEvent) and `content` (its `ContentEnvelope`, same event id) | 202 with the `/events` result plus `capture`: `captured`, `skipped_no_policy`, `dropped`, `shed` or `failed` |

The scope answer never carries a refusal reason, policy text, sampling, detector configuration
or other sources; a domain that is not covered, unknown or foreign gets the same answer,
`allowed` false. A source that is not the caller's is 403. The event on the content route is processed
exactly as on `/events`; content that is not captured is dropped, and the event is still
accepted.

#### `capture_source` on stored interactions

The edge sets it from what it knows; a client never names it.

| Value | Set when |
|---|---|
| `otlp_attributes` | Content taken from the OTLP traces route (body attributes or tool parts) or from CloudEvents telemetry on `/events` |
| `gateway_log` | Content pushed to the content route by a producer whose source is registered as a gateway (the gateway poller) |
| `edge_push` | Content pushed to the content route by any other producer (the agent SDK) |

#### Status rows and counters

The capture status route (`GET /api/v1/admin/interactions/capture-status`) lists one row per
source, `sdk`, `otlp_tool_parts` and `gateway_log`, each with `state` (`ok`, `disabled` or
`not_supported`), `reason` and `captured`:

- `disabled` carries the deployment's off reason from "When content is captured".
- `gateway_log` is `not_supported` with `government_unverified` in Azure Government, whatever
  the policy says.
- `ok` means only that the edge accepts content from that source. Whether anything is sent is
  decided by the agent's opt-in and by the worker switch, which the API cannot see.
- `captured` counts successful captures per source (for `otlp_tool_parts`, spans captured with
  an allowed tool part). It is `null` whenever the counters are hidden (a domain-scoped caller).

`counters.dropped_reasons` counts pushed content dropped while capture was active, by reason:

| Reason | Meaning |
|---|---|
| `envelope_invalid` | The `ContentEnvelope` failed its schema or part rules |
| `cloud_mismatch` | The envelope names another cloud |
| `source_id_mismatch` | The envelope names another source than the event's stamped source |
| `event_id_mismatch` | The envelope's event id is not the event's |
| `trace_id_mismatch` | The envelope's trace id is not the event's (checked only when the event has one) |
| `duplicate_part` | A part name appears twice |
| `blank_content` | Every part is blank, or a cut part too short to keep any of it |
| `no_allowed_part` | No part sent is one the policy allows |
| `event_rejected` | The telemetry event itself was rejected, so there is nothing to attach content to |
| `government_unverified` | Content from a gateway-registered source in Government (on any route) |

Content that a policy does not cover is not a drop: it counts under
`capture_skipped_no_policy` and `skipped_reasons`, as for the other paths.

#### Turning sources off

- SDK: unset `NS_AGENT_CAPTURE_ENABLED` (or configure `enabled=False`); the SDK sends nothing.
- Gateway: set `NS_GATEWAY_POLL_CAPTURE_ENABLED=false` and restart the worker; no scope request
  and no content query is made.
- Any source: suspend the capture policy through an approved `capture_policy_change`. The edge
  reads policies at startup, so restart the API (see "Turning capture on and off"). A client
  may keep sending for up to the scope cache lifetime (60 seconds); the edge drops what it
  sends once the policy no longer matches.
- Removing PRP-111 (reverting the PR) removes both routes; interactions already stored stay
  under their retention rule and holds.

#### Known limits of the capture sources

- Azure Government: the gateway source is `not_supported`, and the poller never reads content
  there.
- The APIM chunk format (whether a chunk is a fragment of one JSON text) and whether message
  rows arrive with the gateway row are not verified against a real workspace; the live gate
  `scripts/gates/gateway_capture_live.py` is OPEN until an approved run.
- The poller remembers accepted content ids in memory only. It forgets them on a restart and
  past 50,000 entries (oldest first), so a held window read again after either can capture an
  exchange a second time.
- Window-edge truncation is a time heuristic: the poller cannot see chunk times, so a streamed
  exchange longer than the margin can still be cut without being marked truncated.
- A producer-supplied `payload_ref` in telemetry data is dropped on every route and counted in
  `dropped_fields`; only the capture pipeline sets it.
- Content is sent at most once. The exceptions are the poller cases above; a content post that
  times out may or may not have been stored, and its event is then sent again without content.
- A quoted credential longer than 512 characters with no closing quote is replaced to the end
  of its line, so other text on that line is lost (see the content classification runbook).

### What is stored and what the event carries

The body fields the guard would drop become parts: `prompt` (`prompt`, `gen_ai.prompt`,
`gen_ai.input.messages`, `messages`, any key ending `.prompt`), `response` (`response`,
`completion`, `gen_ai.completion`, `gen_ai.output.messages`, any key ending `.response`) and
`system_instructions` (`gen_ai.system_instructions`). Each part is detected and redacted in
full, then capped; the cap never cuts a placeholder or keeps part of a detected value, and a
part the producer already cut never stores its last 512 characters.

Never stored: credentials and secrets (always the placeholder `[[ns-redacted:<category>]]`,
whatever the policy says) and payment card numbers unless the policy keeps them. Both policy
redaction modes currently behave as `redact_all_detections` except the policy's kept categories.

The event gets only a `payload_ref`: the pointer `interaction:<interaction_id>`, the redaction
state, detected categories, detector-set version, capture policy id and version, and a list of
parts with character counts. It never carries text.

### Failures, shedding and audit

If detection, redaction, key wrap or storage fails, nothing is stored: the event gets a
`payload_ref` with `redaction_state: redaction_failed` that points to an index-only record, the
telemetry is still accepted, and `capture_failed` is counted by reason. Each capture appends an
`interaction.capture` audit record and each drop an `interaction.capture_dropped` record on the
domain chain, with the request's correlation id and ids and counts only; if that audit write
fails, the content is deleted.

Capture is shed before telemetry: when in-flight captures reach the stored setting's
`shed_capture_at_queue_percent` of `NS_INTERACTION_CAPTURE_QUEUE_CAPACITY` (default 64), or a
policy's `sampling.max_per_minute` is exceeded, the event is published without a `payload_ref`
and `capture_shed` is counted. At most `NS_INTERACTION_CAPTURE_MAX_ITEMS_PER_REQUEST` (default
100) items per request are captured.

### Counters

`captured`, `capture_skipped_no_policy` (by off reason), `capture_failed` (by reason),
`capture_shed` and `capture_skipped_item_cap`, shown by the capture-status route and the admin
page Admin, Interaction capture (`/admin/capture`). Neither shows content.

### Worker lifecycle target

The worker cannot read stored settings, so it learns the content location from environment
variables: `NS_INTERACTION_CONTENT_CONTAINER` (unset: no `interaction_content` target, as
before) and, outside `NS_ENV=local`, `NS_INTERACTION_CONTENT_STORAGE_ACCOUNT` (managed or
workload identity, as the archive). Under `NS_ENV=local` it uses the Azurite connection string.
A container without blob access is logged and registers nothing. These values MUST match the
`content_container` and the storage account of the `interaction_capture` stored setting the API
uses; if they differ, a purge removes index rows but leaves the encrypted blobs behind.

### Turning capture on and off

There is no setting toggle or API route that turns capture on. A policy is proposed and approved
as a `capture_policy_change` action (a domain steward proposes, a second steward approves) once
PRP-108 ships; until then only the `NS_ENV=local` seed creates one. The matcher reads policies
once at startup, so restart the API after a policy change. To stop capture, disable the
`interaction_capture` stored setting and restart, or set `retain_prompt_response_bodies` to
false. Stored content expires through its retention rule or is purged through the lifecycle API.

## What the store accepts

The write API takes only a PRP-99 `RedactedContent` document, never a string or bytes. Before
any I/O the document is validated against the `RedactedContent` JSON Schema, including the
`secret_free_text` patterns that Pydantic ignores (ADR-0004). A failure is refused with
`content_not_secret_free` and nothing is written. The schema is vendored as package data
(`interactions/redacted_content.schema.json`) because the contract schema files are not in the
runtime images; a drift test rebuilds the bundle from the contract and compares it byte for byte.

The index document is a PRP-99 `InteractionRecord`: metadata only. Its `content_ref` (blob
pointer, key identifier, `aes_256_gcm`, SHA-256 of the stored envelope, byte length) is the only
link to the content, and it holds no hash of plaintext.

## Envelope format

One blob per interaction, named `<customer>/<domain>/<yyyy>/<mm>/<dd>/<interaction_id>.env`
(the domain id is percent-encoded where it contains a slash). The blob is a versioned binary
envelope, big-endian:

| Field | Size |
|---|---|
| Magic `NSEV` | 4 bytes |
| Format version (1) | 1 byte |
| Key identifier (versioned Key Vault key id, or `local:` plus a fingerprint) | 2-byte length, up to 512 bytes |
| Wrap algorithm (`RSA-OAEP-256`, or `local-a256gcm`) | 1-byte length, up to 64 bytes |
| Wrapped data key | 2-byte length, up to 2048 bytes |
| Nonce | 1-byte length, exactly 12 bytes |
| Ciphertext with the 16-byte GCM tag | 4-byte length |

Each interaction gets a fresh 256-bit data key and a fresh random 96-bit nonce. The GCM
associated data binds the customer, domain, interaction id and format version plus the envelope
header (version, key id, wrap algorithm), so a blob copied to another interaction, or a header
edited in place, fails with `content_integrity_failed`. Reads check the stored byte length and
SHA-256 before decrypting.

## Key configuration

The configuration source is the stored setting `InteractionCaptureSetting` (PRP-99):
`kek_provider` (`key_vault_key` or `local_development`), `kek_uri`, the content storage account
and container, and the identity reference used to reach them.

| `kek_provider` | Where it works | Key |
|---|---|---|
| `key_vault_key` | every environment | An RSA key (2048 or 3072 bits recommended) in a vault that uses the Azure RBAC permission model. The workload identity needs only `Key Vault Crypto Service Encryption User` on that key or vault. `kek_uri` is `https://<vault>.vault.azure.net/keys/<name>` (Commercial) or `.vault.usgovcloudapi.net` (Government), with or without a version. |
| `local_development` | `NS_ENV=local` only; refused everywhere else | A 32-byte key file at `NS_INTERACTION_LOCAL_KEY_FILE`, created on first use with owner-only permissions. Never copy it anywhere else. |

The vault host must match the deployment cloud: a Government deployment refuses a Commercial
vault and the reverse (`key_host_refused`), before any token is requested. The vault URI, key
name, key identifier and key material are never logged; `httpx` request logs for key operations
are filtered.

## Key rotation

Create a new version of the same Key Vault key. When `kek_uri` has no version, new interactions
wrap with the current version (resolved once per process; restart the workers to pick up a new
version promptly). Every envelope records the exact versioned key id it was wrapped with, and
unwrap always uses that recorded version, so old versions keep decrypting old content. Do not
disable or delete an old key version while content wrapped by it is still retained; once all
such content has expired (at most the retention rule's maximum after the rotation), the old
version may be disabled. A recorded key id that names a different vault or key is refused.

## Purge, holds and expiry

- Expiry runs through the lifecycle engine for the data class `interaction_content`. A record is
  due at the earlier of its own `expires_at` (the earlier of the capture policy's
  `retention_days` and the rule's `max_retention_days`) and `captured_at` plus the rule's
  `max_retention_days`, never before `min_retention_days`.
- A legal hold that selects `data_class=interaction_content`, a record, or a subject keeps the
  record; the outcome records `LEGAL_HOLD`.
- The lifecycle hold registry decides what is held. `legal_hold_ids` on an index record is a copy
  for display: the explorer and an export mark such a record as held, but the purge never reads the
  field, and nothing keeps it in step with the registry. Check the registry
  (`GET /api/v1/lifecycle/holds`) before you rely on a hold.
- An expiry sweep reads up to 20 pages of a class and expires at most one page size of records
  (default 100). Held records and records that are not due do not count, so they never keep later
  ones from expiring. The next sweep goes on where the last one stopped.
- A purge deletes the blob first, then the index document, and deletes only the blob name the
  store computes for that interaction, never a pointer read from the document. A purge
  interrupted between the two steps reads as `content_purged` and is completed by the next run.
- Lifecycle export returns index metadata only and never decrypts. Pseudonymize deletes the
  content blob and clears `principal_id` and `content_ref` (content cannot be pseudonymized in
  place; PRP-83 confirms the data-subject semantics).
- Turning `retain_prompt_response_bodies` off stops new writes immediately; stored content then
  expires through its rule. Reverting the code leaves blobs nothing can read: purge them first
  through the lifecycle API (`lifecycle.manage`).

## Reason codes

| Reason | Meaning |
|---|---|
| `content_retention_not_enabled` | The retention policy does not opt in (see above); nothing written |
| `content_not_secret_free` | The content failed the `RedactedContent` schema; nothing written |
| `content_integrity_failed` | Tampered or mismatched envelope, header, size, hash or key id |
| `key_wrap_unavailable` | Key Vault unreachable, throttled (429), timed out or answered badly |
| `key_host_refused` | The `kek_uri` is malformed or names another cloud's vault |
| `content_purged` | The index exists but its content was purged |
| `interaction_not_found`, `interaction_exists` | Read of an unknown id; second write of the same id |
| `content_record_mismatch`, `interaction_index_invalid` | The index document disagrees with the content or the contract |
| `interaction_store_unavailable`, `content_container_missing` | Cosmos or blob storage unavailable; the content container is missing outside `NS_ENV=local` |
| `invalid_query` | An index query or continuation token that does not belong to that query |
| `interaction_explorer_unconfigured` | The explorer is off (PRP-104, see "When the explorer is off"); 503 |
| `interaction_purpose_invalid` | Missing, unknown or unsafe purpose code or case reference; 422 before any read |
| `audit_write_failed` | The fail-closed content-read, export or download record could not be written; 503, nothing decrypted |
| `tenancy_mismatch`, `permission_missing`, `target_out_of_scope`, `domain_not_readable` | Content read or export refused (wrong cloud or customer, no unexpired permission, other domain, no `data.read` there); 403 with a denial record |
| `interaction_content_purged` | Content read of an interaction whose content is purged; 404 |
| `interaction_batch_too_large` | More than 100 interactions in one replay trace read; 422 |
| `role_assignment_too_long` | An `interaction_investigator` assignment longer than 7 days; 422 |
| `interaction_export_limit_reached` | A 6th open export; 429 with `Retry-After` |
| `interaction_export_selection_too_broad`, `interaction_export_filters_invalid` | Export filters match more than 10,000 interactions, or are invalid; 422 |
| `interaction_export_empty`, `interaction_export_not_found`, `interaction_export_expired` | Nothing matched; unknown export; export past its 24 hours; 404 |
| `export_not_owned` | Manifest or bundle requested by someone other than its creator; 403 |
| `interaction_export_unconfigured`, `interaction_export_storage_unavailable`, `interaction_export_state_unavailable`, `interaction_export_seal_failed`, `interaction_export_integrity_failed` | Export storage not configured or unavailable, cap scan too large, sealing failed, bundle failed its integrity check |

Orphan blobs left by a failed index write are counted on `ns.interactions.store.orphan_cleanup`
(attribute `ns.outcome`: `removed`, `failed`, or `kept` when the outcome of the write is unknown).

## Verification

Every external fact the encryption code relies on was read from the cited page on the status
date. Nothing here is from memory. U-1 and U-2 are the design's verify-first unknowns.

### U-1: Key Vault key wrap and unwrap over REST (confirmed)

| Fact | Value | Source (retrieved 2026-11-25) |
|---|---|---|
| Wrap operation | `POST {vaultBaseUrl}/keys/{key-name}/{key-version}/wrapkey?api-version=2025-07-01`; needs the `keys/wrapKey` permission | [Wrap Key](https://learn.microsoft.com/en-us/rest/api/keyvault/keys/wrap-key/wrap-key) |
| Unwrap operation | `POST {vaultBaseUrl}/keys/{key-name}/{key-version}/unwrapkey?api-version=2025-07-01`; needs the `keys/unwrapKey` permission | [Unwrap Key](https://learn.microsoft.com/en-us/rest/api/keyvault/keys/unwrap-key/unwrap-key) |
| `key-version` | A required path parameter on both operations. A key identifier without a version must be resolved to its current version first (Get Key, which the role below allows through `keys/read`). | same pages |
| Request body | `alg` (required), `value` (required, base64url); `aad`, `iv`, `tag` are optional and only for authenticated symmetric algorithms | same pages |
| Response body | `KeyOperationResult`: `kid` (the versioned key identifier), `value` (base64url). The published wrap sample shows standard base64 characters in `value`, so the decoder accepts both alphabets. | same pages |
| Token scope | `https://vault.azure.net/.default` (Commercial); the Government vault scope is `https://vault.usgovcloudapi.net/.default`, the same scopes the connector-config secret reader already uses | same pages; [Key Vault DNS suffixes](https://learn.microsoft.com/azure/key-vault/general/about-keys-secrets-certificates#dns-suffixes-for-object-identifiers) |
| Algorithm used | `RSA-OAEP-256` on RSA keys (2048, 3072, 4096 bits), software or HSM. `RSA-OAEP` and `RSA1_5` are "not recommended" and are not accepted by this product. AES key wrap (`A256KW`) needs an `oct-HSM` key, which a vault supports only on the Premium tier. | [Key types, algorithms, and operations](https://learn.microsoft.com/azure/key-vault/keys/about-keys-details); [About keys](https://learn.microsoft.com/azure/key-vault/keys/about-keys#key-types-and-protection-methods) |
| Least-privilege role | `Key Vault Crypto Service Encryption User` (`e147488a-f6f5-4113-8e2d-b22465e65bf6`): data actions `keys/read`, `keys/wrap/action`, `keys/unwrap/action` only. Works only on vaults that use the Azure RBAC permission model. | [Built-in roles: Security](https://learn.microsoft.com/azure/role-based-access-control/built-in-roles/security#key-vault-crypto-service-encryption-user); [Key Vault RBAC guide](https://learn.microsoft.com/azure/key-vault/general/rbac-guide#azure-built-in-roles-for-key-vault-data-plane-operations) |
| Vault host per cloud | Commercial `<vault>.vault.azure.net`; Azure US Government `<vault>.vault.usgovcloudapi.net`. Data-plane key operations (including `wrapKey` and `unwrapKey`) go to this host in both clouds. | [Key Vault DNS suffixes](https://learn.microsoft.com/azure/key-vault/general/about-keys-secrets-certificates#dns-suffixes-for-object-identifiers); [Compare Azure Government and global Azure](https://learn.microsoft.com/azure/azure-government/compare-azure-government-global-azure#guidance-for-developers); [Access Key Vault behind a firewall](https://learn.microsoft.com/azure/key-vault/general/access-behind-firewall#control-plane-endpoints) |
| Throttling | Per vault per region, per 10 seconds, "all other transactions" (wrap and unwrap included): RSA 2048 software 4,000, HSM 2,000; RSA 3072 software 1,000, HSM 500; RSA 4096 software 500, HSM 250. Limits are weighted and enforced on their sum; the subscription-wide limit is five times the per-vault limit. Exceeding them returns HTTP 429. | [Azure Key Vault service limits](https://learn.microsoft.com/azure/key-vault/general/service-limits) |
| Retry guidance | Clients that call the REST API directly should retry with exponential backoff on throttling. | [Reliability in Azure Key Vault](https://learn.microsoft.com/azure/reliability/reliability-key-vault#resilience-to-transient-faults) |

What this means for capacity: each captured interaction costs one wrap, and each content read
costs one unwrap. With an RSA 2048 software key, one vault absorbs about 400 such operations per
second before it returns 429. Use RSA 2048 or 3072 for the key-encryption key, not 4096.

Not verified on any page: a Government-specific statement that the role and the wrap operations
behave identically there. The DNS-suffix and data-plane pages list Government with the same key
operations; a live wrap in each cloud is evidence owed by PRP-136 (gate OPEN). If a cloud turns out
not to support key wrap, content capture is disabled there with `key_wrap_unavailable`. No weaker
fallback, such as a Key Vault secret used as the key-encryption key, is built (GD-18).

### U-2: the `cryptography` library for AES-256-GCM (confirmed)

| Fact | Value | Source (retrieved 2026-11-25) |
|---|---|---|
| Version | `cryptography` 50.0.2, already in the lockfile as a transitive dependency; the same version is imported in the workspace environment | `uv.lock`; `importlib.metadata.version("cryptography")` |
| Licence | `Apache-2.0 OR BSD-3-Clause` (package `License-Expression` metadata), already an allowed row in the licence report | installed package metadata; [cryptography on PyPI](https://pypi.org/project/cryptography/) |
| Key | `AESGCM.generate_key(bit_length=256)` returns a random key; bit length 128, 192 or 256 | [AEAD docs, 50.0.2](https://github.com/pyca/cryptography/blob/50.0.2/docs/hazmat/primitives/aead.rst) |
| Encrypt | `AESGCM(key).encrypt(nonce, data, associated_data)` returns the ciphertext with the 16-byte tag appended; never reuse a nonce with a key; NIST recommends a 96-bit (12-byte) nonce | same page |
| Decrypt | `AESGCM(key).decrypt(nonce, data, associated_data)`; raises `cryptography.exceptions.InvalidTag` when the ciphertext, key, nonce or associated data is wrong | same page |
| Size limit | `encrypt` raises `OverflowError` when data or associated data exceeds 2^31 - 1 bytes | same page |

A local round trip (`encrypt` then `decrypt` with associated data) was run against the installed
50.0.2 on the status date and returned the plaintext.

## Interaction explorer, audited content reads and export

Status date: 2026-11-28 (PRP-104). The explorer is the only path by which a person sees
captured content. Metadata (who, when, which agent, tool and data asset, detected categories,
redaction state) is browsable with ordinary read access; content is readable only by a
time-bound investigator who states a purpose, and every content read and every export is
audited before anything is decrypted. The explorer shows only what the store holds: redacted
content. A value redaction removed at capture was never stored and cannot be recovered here.

The explorer is an investigation aid over captured, redacted interactions. It is not a data
loss prevention product, an e-discovery system or a compliance attestation, and detection
coverage is "structured identifiers only" (the label the UI shows next to findings).

### Assigning the `interaction_investigator` role

Content access needs the role `interaction_investigator`, which holds exactly two permissions,
`interaction.read` and `interaction.export`. No other role holds either, admin included.

| Rule | What happens otherwise |
|---|---|
| The role is privileged: every assignment needs `expires_at` | 422 (the privileged-role rule) |
| `expires_at` is at most 7 days from now (GD-16) | 422 `invalid_schema`, reason `role_assignment_too_long` |
| Only an admin with customer-wide `policy.manage` may assign or remove it | 403 `customer_scope_required` |
| Nobody may assign it to themselves | 403 `self_modification_forbidden` |
| The assignment is bound to named domains | Content of any other domain stays refused |

Assign it through the identity admin API or the Admin, Identity page, like any other role
assignment; the change is audited on every named domain's chain. Renew a longer investigation
with a new assignment once the previous one is about to expire.

The investigator ALSO needs a viewer (`data.read`) assignment in the same domain. Listing
interactions needs `data.read`, and a content read or export is refused with
`domain_not_readable` in a domain where the caller cannot also list the interaction. Assign
both together.

### Why admin cannot read content

By owner decision GD-2, content access is separated from administration: an admin can grant
the investigator role to someone else but holds neither content permission, and cannot grant it
to themselves. This follows the existing separation of duties in which admin holds no audit or
evidence permissions. Every other role (security auditor, steward, analyst, viewer) is refused
content too, each refusal with a denial record.

### Purposes

Every content read and export states a purpose (PRP-99 `InteractionAccessPurpose`): a
`purpose_code` and an optional `case_ref`.

| `purpose_code` | Use it for |
|---|---|
| `incident_investigation` | A security or operational incident |
| `policy_violation_review` | Reviewing a governance policy violation |
| `legal_hold_review` | Reviewing content kept under a legal hold |
| `data_subject_request` | Answering a data-subject request |
| `security_review` | A planned security review |
| `quality_review` | A quality review of agent answers |

`case_ref` is a slug-style record id of the case in your own tracker (for example
`inc-2026-0142`), never prose. A missing or unknown code, free text, an e-mail-shaped value or a
GUID-shaped reference is refused with 422 `interaction_purpose_invalid`: the audit content guard
would refuse it, and nothing is read. The code and the reference are bound into the audit
record's `state_digest`, never stored in clear.

### Browsing metadata

The page Governance, Interactions (`/interactions`) lists and filters a domain's captured
interactions and shows each one's findings and redaction state. It uses two routes, both
`data.read` in the path domain:

| Route | Returns |
|---|---|
| `GET /api/v1/domains/{domain_id}/interactions` | A page of `InteractionRecord` metadata; filters `agent_id`, `principal_id`, `from` (inclusive), `to` (exclusive), `tool_id`, `data_asset_id`, `detected_category`; bounded `page_size`, opaque `continuation` |
| `GET /api/v1/domains/{domain_id}/interactions/{interaction_id}` | One `InteractionRecord` |

Neither has a content field. Each allowed call writes an allowed-read record
(`interaction.search` or `interaction.metadata_read`); a caller without `data.read` in the
domain gets 403 and a denial record.

### Reading content

`POST /api/v1/domains/{domain_id}/interactions/{interaction_id}/content-reads` with the purpose
as the body. The UI asks for the purpose in the "Reveal content" dialog. Checks run in this
order, and nothing is decrypted unless every earlier step passed:

1. Purpose: 422 `interaction_purpose_invalid`, with no read and no record.
2. Authorization: deployment cloud and customer, an unexpired `interaction.read` in the domain,
   and `data.read` there. 403 (`tenancy_mismatch`, `permission_missing`,
   `target_out_of_scope`, `domain_not_readable`) with a denial record.
3. Metadata: an unknown interaction, or one of another cloud, customer or domain, is 404
   `interaction_not_found`; purged content is 404 `interaction_content_purged`.
4. Audit, fail closed: one `interaction.read` record is appended. If it cannot be written the
   answer is 503 `audit_write_failed` and nothing is decrypted.
5. Decrypt: the stored `RedactedContent` is returned with `Cache-Control: no-store`.

The route first requires `interaction.read` as a gate, so a caller without it gets 403 even
when the purpose is also invalid.

### Exporting

`POST /api/v1/domains/{domain_id}/interaction-exports` with a purpose and filters (`from`,
`to`, `agent_ids`, `detected_categories`) needs `interaction.export` (and `data.read`) in the
domain and answers 201 with an `InteractionExportManifest`.

| Limit (GD-17) | Behaviour |
|---|---|
| At most 500 interactions per bundle | Newest first; the rest, and purged ones, are counted in `excluded_count` |
| One domain per export | The path domain |
| At most 5 open exports per investigator | The 6th is 429 `interaction_export_limit_reached` with `Retry-After` (seconds until the oldest open export expires) |
| The bundle expires 24 hours after creation | Afterwards 404 `interaction_export_expired` and its blobs are deleted |
| Selections matching more than 10,000 interactions | 422 `interaction_export_selection_too_broad`; narrow the filters |

The export appends one fail-closed `interaction.export` record before any content is read; the
bundle is sealed with the same envelope and content key as the store and written with its
manifest under `exports/` in the content container. Only the creator can read the manifest
(`GET .../interaction-exports/{export_id}`) and download the bundle
(`GET .../interaction-exports/{export_id}/bundle`); another investigator gets 403
`export_not_owned` and creates their own export with their own purpose. Each download appends
its own fail-closed `interaction.export_download` record before the bundle is opened and is
served with `Cache-Control: no-store`.

Held content is exportable (the manifest's `includes_held_content` says so). Nothing in the
explorer deletes interaction content; only expired export blobs are removed.

### Replay payloads

The replay trace route returns span bodies only for an investigator:
`GET /api/v1/replay/domains/{domain_id}/traces/{trace_id}?include_payload=true&purpose_code=...`
(optional `case_ref`). The caller must hold an unexpired `interaction.read` in the domain and
the explorer must be installed. The `interaction:` pointers of the trace's redacted spans are
read under ONE `interaction.read` record per trace read, listing the interaction ids, before
anything is decrypted. A trace naming more than 100 distinct interactions is 422
`interaction_batch_too_large` with no audit and no decrypt; read those through the
content-reads route. An investigator with an invalid purpose gets 422
`interaction_purpose_invalid`. Everyone else, admin and viewers included, gets the same
payload-free detail as before, with no error and no record.

### What the audit records show

| Operation | Written when | Chain |
|---|---|---|
| `interaction.search` | An allowed metadata list | Domain |
| `interaction.metadata_read` | An allowed metadata detail | Domain |
| `interaction.read` | Before a content read or a replay batch is decrypted (fail closed) | Domain |
| `interaction.export` | Before an export reads content (fail closed) | Domain |
| `interaction.export_download` | Before a bundle is opened (fail closed) | Domain |

Each record carries the actor, the subject (the interaction, the domain for a batch, or the
export id), the correlation id, and a `state_digest` over the interaction ids with the purpose
code and case reference. Purpose and case reference are inside the digest, never in clear, and
no record carries content. Refusals produce denial records with their reason code.

### When the explorer is off

The readiness component `interaction_explorer` is optional and never blocks readiness. While it
is off, the explorer routes answer 503 `interaction_explorer_unconfigured` and the replay route
stays payload-free. The off reason is logged at startup; the first failing gate wins:

| Off reason | Meaning |
|---|---|
| `startup_pending` | The builder has not run yet |
| `setting_absent` | No `interaction_capture` stored setting exists at all |
| `retention_not_enabled` | The retention policy does not opt in to bodies |
| `key_vault_not_configured`, `key_host_refused`, `blob_not_configured`, `cosmos_unconfigured`, `local_key_not_allowed` | The store cannot be built (see "Key configuration") |
| `customer_unconfigured` | The deployment's customer id is not resolved |
| `audit_unavailable` | No audit repository; content is never read unaudited |
| `explorer_build_error` | An unexpected error (logged by type only) |

The explorer stays ON when the `interaction_capture` setting exists but capture is disabled:
stored, possibly held, content can still be investigated after capture stops. Exports are
optional inside the explorer: when the content container or key wrapper cannot be built the
explorer still installs and the export routes answer 503 `interaction_export_unconfigured`.

Note: the `interaction_capture` setting key is still pending in core (`PENDING_SETTING_KEYS`),
so a real deployment reads it as absent and the explorer reports `setting_absent` until
PRP-108/109 make the setting loadable.

### `content_rule` policies

PRP-105's `content_rule` policy kind is evaluated over the interaction index through an
index-only finding reader (category counts and interaction ids, never content, never a decrypt).
In the API it is bound when the interaction store can be built, the same gate as the explorer;
otherwise `content_rule` is `evaluator_unavailable` and a policy using it is refused at publish
dry run with `rule_kind_unavailable`. The policy evaluation worker binds it when
`NS_INTERACTION_CONTENT_CONTAINER` is set and Cosmos is configured. The two signals are
independent, so check both components after a configuration change; the binding is resolved
at startup, so restart after changing it.

### Copilot and MCP never see content

By owner decision GD-3, no copilot tool and no MCP tool can reach the content reader or the
store's content read; a structural test enforces it. Metadata-only tools arrive with PRP-116.

### Known limits

- The 7-day investigator cap is enforced by the identity admin API, not in core: the sandbox
  grant script does not apply it.
- The open-export cap is checked per replica, so concurrent creates on several replicas can
  pass 5; the cap scan answers 503 `interaction_export_state_unavailable` past 2,000 manifests
  per customer.
- No metadata access entry is written on the interaction index; the fail-closed audit record is
  the access trail.
- An investigator whose cloud or customer does not match the deployment gets 403 on replay with
  `include_payload=true` rather than the payload-free detail.
- The explorer turns off with `retention_not_enabled` even though held content may still exist.
- A non-creator asking for an expired export gets 403 rather than 404; an orphan bundle can
  remain if cleanup after a failed export fails.
- The replay page UI does not yet offer the payload flow; use the content-reads route or the
  Interactions page.
