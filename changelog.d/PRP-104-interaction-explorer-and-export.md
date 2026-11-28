### Added
- Interaction explorer (PRP-104, closes #388): the only path by which a person sees captured
  interaction content. New permissions `interaction.read` and `interaction.export`, held only by
  the privileged, time-bound role `interaction_investigator` (admin holds neither, GD-2); an
  assignment longer than 7 days is refused with `role_assignment_too_long`.
- Metadata explorer routes `GET /api/v1/domains/{domain_id}/interactions` and
  `.../interactions/{interaction_id}` (`data.read`; filters by agent, principal, time, tool,
  data asset and detected category; bounded pages; allowed-read records
  `interaction.search` and `interaction.metadata_read`). No content field.
- Audited content read `POST .../interactions/{interaction_id}/content-reads`: a PRP-99 purpose
  code (optional case record id) is required, and one fail-closed `interaction.read` audit
  record, with the purpose bound into `state_digest`, is appended before anything is decrypted.
  The stored redacted content is returned with `Cache-Control: no-store`.
- Bounded export `POST .../interaction-exports` with manifest and bundle routes: at most 500
  interactions from one domain (`excluded_count` for the rest), at most 5 open exports per
  investigator (429 `interaction_export_limit_reached` with `Retry-After`), 24-hour expiry,
  creator-only access, the bundle sealed with the content envelope under `exports/` in the
  content container, and fail-closed `interaction.export` and `interaction.export_download`
  records.
- Replay payloads for investigators: `include_payload=true` with `purpose_code` (and optional
  `case_ref`) attaches span bodies through one audited batch read per trace; more than 100
  interactions is 422 `interaction_batch_too_large`. Everyone else keeps the payload-free
  detail.
- Optional readiness component `interaction_explorer` (503 `interaction_explorer_unconfigured`
  while off, with the off reason logged).
- PRP-105's `content_rule` policy kind is now available where interaction storage is
  configured: an index-only finding reader (category counts and interaction ids, never content)
  is bound in the API and the policy evaluation worker.
- The page `/interactions` (Governance, Interactions): list and filters, findings with the
  "structured identifiers only" coverage label, a purpose dialog before revealing content, and
  the export flow with its manifest.
- Runbook section "Interaction explorer, audited content reads and export" in
  `docs/runbooks/interaction-audit.md`.

### Security
- Captured content never reaches the copilot or MCP (GD-3): structural import and tool-list
  tests, and canary tests over logs, audit records, SIEM events and the OpenAPI examples.
- Every content read and export is refused with a denial record for admin, security auditor,
  steward, analyst, viewer, an expired investigator and an investigator of another domain,
  customer or cloud.
- A replay span body comes only from the record the trace assembly shows for that span (same
  trace, first record per span id), never from another interaction's pointer.
