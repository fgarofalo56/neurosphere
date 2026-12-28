# ADR-0004: Contract versioning, code generation and drift check

- Status: accepted (PRP-01 item 6; confirmed by the PRP-01 review pass)
- Date: 2026-10-10
- Deciders: Frank Garofalo
- Relates to: PRP-01 Clarifications 2, 3, 4 and 6; ADR-0002 (stack pins); gate G08

## Context

PRP-01 makes JSON Schema 2020-12 under `packages/contracts/schemas/` the single source of
truth for every wire and persisted document. Pydantic v2 and TypeScript bindings are
generated from it and committed, so 26 downstream PRPs build against one shape. That only
holds if (a) the schemas evolve under a rule consumers can rely on, (b) generation is
reproducible byte-for-byte, and (c) CI notices when someone edits a schema without
regenerating, or hand-edits a generated file. Generators also disagree with each other and
with JSON Schema on `oneOf`, `const` and conditionals (PRP-01 gotcha), so the bindings must
not be trusted by inspection.

## Decision

### Layout: one directory per major version

- Every schema is `packages/contracts/schemas/<area>/v<major>/<name>.schema.json`. Areas
  today: telemetry, cost, catalog, actions, audit, scope, query, chart, recommendations,
  evaluation, deployment, connectors, errors, admin, compliance, map, interactions, policy,
  notifications. All are `v1`.
- `$id` is `https://neurosphere.invalid/schemas/<area>/v<major>/<name>.schema.json`, a
  reserved-domain placeholder that is never resolved. Every `$ref` is a relative file
  reference (`common.schema.json#/$defs/x`, `../../actions/v1/actor.schema.json`); remote
  `$ref` is forbidden and the generator refuses one.
- File names are kept as authored (catalog uses snake_case such as `agent_version`, other
  areas kebab-case such as `telemetry-event`). Generated module paths mirror the schema path:
  `neurosphere_contracts.<area>.v1.<name_with_underscores>` and
  `packages/contracts/ts/src/<area>/v1/<name>.ts`.
- Data files beside the schemas (`transitions.json`, `confirmation-hash.json`,
  `error-codes.json`, `id-corpus.json`) and `examples/` folders are not schemas and are not
  generated from.

### Additive-only within a major

Inside `v1` a change is allowed only if every document valid before stays valid after, and
every consumer built against the old bindings keeps compiling:

- allowed: a new **optional** property (nullable or with a default), a new `$defs` entry, a new
  schema file, a new enum value only on fields documented as open-ended, a looser bound only
  when no consumer relies on the tighter one, description changes;
- not allowed (needs `v2`): removing or renaming a property, changing a type, making an
  optional property required, tightening a pattern or bound, removing an enum value, changing
  `additionalProperties` or a `$ref` target's shape.

Every object keeps `additionalProperties: false` and the generated Pydantic models set
`extra="forbid"` (Clarification 6). That makes "add an optional field" a coordinated change:
writers must not emit the new field until readers run the regenerated bindings.

### Breaking changes and deprecation

- A breaking change creates `<area>/v2/` alongside `v1`; `v1` stays generated and supported.
- Deprecating a field or schema in `v1`: add `"deprecated": true` and a description naming
  the replacement and the PRP that removes it. Readers keep accepting it; writers stop
  emitting it.
- A `v1` schema is removed only after (1) its `v2` replacement shipped, (2) no persisted
  document of the old major remains or a migration has run, and (3) an ADR records the
  removal. No stability beyond these rules is promised ("no future refactoring" is not a
  claim this project makes).

### `schema_version`

- Required on every persisted and wire document (Clarification 4).
- Format `1.x.y`, the canonical pattern being
  `^1\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$` (no leading zeros). The major equals the
  directory; `x` increments on each additive change; `y` on description-only or clarifying
  changes.
- Readers accept any `1.x.y`; a reader that sees `2.x.y` in a `v1` channel rejects it with
  `invalid_schema`.

### Generators and pins

| Tool | Pin | Licence | Scope | Source |
|---|---|---|---|---|
| datamodel-code-generator | 0.86.0 | MIT | dev (Python codegen) | https://pypi.org/project/datamodel-code-generator/ |
| json-schema-to-typescript | 16.0.0 | MIT | dev (TS codegen) | https://www.npmjs.com/package/json-schema-to-typescript |
| typescript | ~6.0.0 (6.0.3 locked) | Apache-2.0 | dev (typecheck) | ADR-0002 |
| vitest | ^4.0.0 (4.1.11 locked, same range as `frontend/`) | MIT | dev (test runner for item 7) | ADR-0002 |
| ruff | workspace pin (0.16.x) | MIT | dev (formats generated Python) | ADR-0002 |

Pins are exact for the two generators: datamodel-code-generator in the `dev` dependency group
of `packages/contracts/python/pyproject.toml`, json-schema-to-typescript in the
`devDependencies` of `packages/contracts/ts/package.json`, both locked in `uv.lock` and
`pnpm-lock.yaml`, and repeated as constants in `packages/contracts/scripts/generate.py`.
`test_generate.py` fails if any of these five places disagree or if this table is not
updated; `generate.py` refuses to run when the installed version differs from the pin.

Transitive licences observed from installed metadata on 2026-10-10: datamodel-code-generator
pulls argcomplete (Apache-2.0), black (MIT), genson (MIT), inflect (MIT), isort (MIT), jinja2
and markupsafe (BSD-3-Clause), more-itertools (MIT), mypy-extensions (MIT), **pathspec
(MPL-2.0, dev-only, accepted under the ADR-0002 dev-only rule)**, pytokens (MIT), pyyaml (MIT)
and typeguard (MIT). json-schema-to-typescript pulls @apidevtools/json-schema-ref-parser,
prettier, lodash, js-yaml, minimist and tinyglobby, all MIT. None ship in a runtime artefact.
The licence register (`docs/licenses.md`, ADR-0002 appendix) must be regenerated with
`python scripts/licenses_report.py` when these land (PRP-00 owns that file).

### Deterministic generation

`python packages/contracts/scripts/generate.py`:

1. discovers `*/v*/*.schema.json` in sorted order;
2. stages projected copies (below) into a temporary directory, renaming `x.schema.json` to
   `x.json` and rewriting relative `$ref` targets to match, so module names are clean;
3. runs datamodel-code-generator (`--no-allow-remote-refs`, `--disable-timestamp`,
   `--extra-fields forbid`, a fixed header, strict `str`/`int`/`float`/`bool`, `date-time` and
   `date` kept as pattern-checked strings) and formats the result with the workspace ruff;
4. runs json-schema-to-typescript through `scripts/json2ts.cjs` with the HTTP resolver
   disabled, `additionalProperties: false`, fixed prettier options and a fixed banner;
5. writes LF-only files and a generated `ts/src/index.ts` that exports each root type by
   title and each schema as a namespace (`CatalogAgentVersionV1`).

Every generated file starts with `GENERATED - do not edit.` No timestamps, absolute paths
or generator command lines appear in output. Running the script twice produces no diff.

### Generator disagreement (oneOf, const, conditionals) and the mitigation

Neither generator implements `if`/`then`/`else`/`not`, and both mistranslate them:
json-schema-to-typescript turns a conditional-only `allOf` member into
`{[k: string]: unknown}` and intersects it with the object, re-opening a closed object;
datamodel-code-generator distributes an `allOf` of `anyOf` branches into a `RootModel`
union of numbered multiple-inheritance classes while still dropping the rule. Mitigation:

- Both generators receive a **shape projection**: conditionals removed, `allOf` members with
  no `type`/`$ref` dropped, `$defs` that became annotation-only dropped. Shapes, required
  lists, enums, `const`, patterns, bounds and nullability are kept. For TypeScript, an
  annotation-only subschema ("any JSON") becomes `unknown` and a `$defs`-only library root
  becomes `never` via the generator's `tsType` escape hatch.
- **JSON Schema stays authoritative.** Generated models are a typed convenience, not the
  validator of record. Ingress paths validate against the JSON Schema (jsonschema 4.26) as
  well as the model; PRP-01 item 7 runs the same golden fixtures through JSON Schema,
  Pydantic and TypeScript.
- Measured on the in-repo examples on 2026-10-10: the Pydantic models accept 98 of 98
  valid examples and reject 144 of 226 invalid ones. All 82 they accept are cross-field
  conditional rules (for example estimated cost without `price_version`, inferred edge
  without evidence, audit chain head with `previous_hash`). The unprojected generator output
  rejected the same set. `tests/contracts` asserts that JSON Schema rejects all 82. Code that needs those rules must validate against the schema.
- Generated Python carries `# pyright: reportAssignmentType=false, reportInvalidTypeForm=false`:
  datamodel-code-generator emits `constr(...)` dict keys for `patternProperties` and literal
  defaults on `RootModel`-typed fields, which pyright rejects although Pydantic accepts them.
  The suppression covers generated files only.

### Python `$` matches before a trailing newline

In Python `re`, `$` also matches just before a final `\n`, so `re.match(r"^[a-z]+$", "abc\n")`
succeeds; ECMA-262, which JSON Schema patterns follow, does not. The Python `jsonschema`
library uses `re.search` and therefore **accepts** `"abc\n"` against such a pattern;
Pydantic (Rust regex in pydantic-core) rejects it. Any hand-written Python check of a
canonical ID, pseudonym or other anchored pattern must use `re.fullmatch` (or `\Z`), and
contract tests must include trailing-newline cases so the two engines are compared.

### Where the drift check runs

A new workflow, `.github/workflows/contracts.yml`, runs on push to `main`, on pull requests
and on demand. It installs the locked toolchains, runs
`python packages/contracts/scripts/generate.py --check` (regenerates into a temporary
directory and exits 1 on any added, removed or changed file), then `pytest
packages/contracts/scripts` with `NS_CODEGEN_REQUIRED=1` (a missing generator fails instead of
skipping) and the TypeScript typecheck. No step suppresses a failing exit code. A separate
file was chosen over editing `ci.yml` because PRP-01 item 6 does not own `ci.yml`, and the
existing `python` job installs neither Node nor the generator dev group. In `ci.yml`, the
idempotence test in `test_generate.py` skips with a reason; the other tests run.

## Consequences

- Adding a field means: edit the schema, bump `schema_version` minor in its documentation,
  run `generate.py`, commit schema and bindings together. CI rejects a schema-only commit.
- A generator upgrade is a reviewed change: bump the pin in all five places, regenerate,
  inspect the diff, and repeat the examples smoke comparison.
- Schema defects found while building the generator are reported to the schema owners, not
  patched here. At 2026-10-10 nine schemas in six areas still use the looser
  `^1\.[0-9]+\.[0-9]+$` for `schema_version` (catalog `common`, which every catalog schema
  references; actions intent, approval and transitions; audit; errors; both deployment
  schemas; connectors) instead of the canonical pattern above. Tightening it is a pattern
  change, so it must land before any `v1` document is persisted.

## References

- JSON Schema 2020-12: https://json-schema.org/draft/2020-12 (observed 2026-10-10).
- datamodel-code-generator 0.86.0: https://pypi.org/project/datamodel-code-generator/
  (released 2026-09-24, observed 2026-10-10).
- json-schema-to-typescript 16.0.0: https://www.npmjs.com/package/json-schema-to-typescript
  (released 2026-08-28, observed 2026-10-10).
- Python `re` `$` semantics: https://docs.python.org/3/library/re.html (observed 2026-10-10).
- PRP-01: `PRPs/active/PRP-01-contracts-and-schemas.md`.

## Amendment note (2026-10-11)

PRP-02 item 0 amended `CapabilityMatrixEntry` in place: added `id`; changed the `availability`
and `ga_status` vocabularies (`deprecated` and `retired` dropped); made `authorization_scope`
a citation string; and allowed region `*`. This is a deliberate v2-class change made in place
because no consumer of the entry existed yet.

## Amendment note (2026-11-14, PRP-37)

**Additive-only is now enforced by a test.** `tests/contracts/test_additive_only.py`
compares every `*/v1/*.schema.json` with the committed snapshot in
`tests/contracts/fixtures/v1-baseline/` and fails on a removed schema, subschema, property or
`$defs` entry, a removed enum value or changed `const`, a newly required property, a narrowed
`type`, a tightened bound, any `pattern` change, a newly closed object or a changed `$ref`.
New schemas, properties, enum values and appended `allOf` members are not compared; a new
conditional that narrows existing documents remains a review item. Deliberate exceptions live
in the test's `ALLOWED_TIGHTENINGS` with a reason and must be listed here; a stale entry fails
the suite. The snapshot is refreshed (`python tests/contracts/test_additive_only.py --refresh`)
only after an accepted change, and the allowlist is emptied in the same change.

**The single v1 tightening (PRP-37 Clarification 7, an ASSUMPTION at plan time).**
`connectors/v1/connector-manifest.schema.json`:

- `scopes` items (`/properties/scopes/items`, `pattern`): at most 128 characters (was 256).
- `documentation_url` (`/properties/documentation_url`, `maxLength` and `pattern`): at most
  512 characters (was 2048) and at most 128 characters per path segment.

Allowed in place because no manifest in the repository exceeds the caps (the contract
examples and the SDK interop fixtures under `connectors/**` are validated by
`tests/contracts/test_connector_manifest.py`; the reference connectors' built manifests by
`tests/unit/connector_conformance`), and because a long opaque scope or URL path is the only
place left in a manifest where a secret could hide. `credential_ref.name` is unchanged.

**Additive v1 revisions in the same PRP:** the new `admin/v1` family; `CostRecord.tags`
(optional, nullable; #190); `StructuredQuery` entities `grant` and `mcp_server` and relation
`grants_access_to` (traversal `relations.maxItems` 9 to 10; #148); error codes `not_found`
(404), `method_not_allowed` (405), `payload_too_large` (413) and `internal_error` (500) in
`error-codes.json` (table `schema_version` 1.1.0), `ProblemDetails` and the `AuditRecord`
denial codes, with one `neurosphere_core.errors` class each.

## Amendment note (2026-11-19, PRP-70)

**Additive v1 revisions for the restored original scope.** No existing schema was tightened;
the change was reviewed against the additive-only test before the snapshot moved.

- `catalog/v1`: `$defs` `tag`, `tags`, `capability`, `capabilities`, `environment`,
  `sensitivity_category`, `sensitivity_categories`, `residency_geography` and `semver`;
  optional `tags`, `capabilities`, `environment`, `semver`, `sensitivity_categories` and
  `residency_geography` properties on the entities that carry them; new schemas
  `EntityRevision` and `EntityRevisionDiff`.
- `query/v1`: `StructuredQuery` keyword fields `tag`, `capability`, `sensitivity_category`,
  `residency_region`, `residency_geography` and boolean field `contains_personal_data`. On a
  list-valued field `eq` means contains, `in` contains any, `ne` and `not_in` contain none.
- `recommendations/v1`: `AgentMatchRequest`, `AgentMatchResponse`,
  `AgentMatchFeedbackRequest` and `AgentMatchFeedback`. The `configuration_finding` and
  `unregistered_ai_resource` kinds had already shipped with PRP-61.
- `compliance/v1`: `framework_id` values `soc2_tsc`, `iso_27001_annex_a`, `gdpr`,
  `nist_800_53_r5`, `eu_ai_act` and `iso_42001` (fold F2). A framework id names a mapping
  target; it is not a statement that a deployment conforms to that framework.
- `telemetry/v1`: optional nullable `tool`, `service` and `mcp_server_ref` on
  `TelemetryEvent` (fold F1), documented as added in `schema_version` 1.1.0. No body-like
  field; `payload_ref` is unchanged.
- New area `map/v1` with the fragment schemas `MapNodeFacets` and `MapTopologyChange` (no
  `schema_version`, like `actions/v1/target-ref`).

**Open-ended enums.** `capability`, `sensitivity_category`, `residency_geography` and
`framework_id` are described as open-ended: readers must tolerate unknown values, so a later
value is an additive change and not a new major.

**Rules JSON Schema enforces and the generated Pydantic models do not.** `uniqueItems` (tags,
capabilities, sensitivity categories), `minProperties` (an empty telemetry `tool` or `service`
object) and the `EntityRevision` body pin by `entity_type` are projected away by the Python
generator, as conditionals already were. They are tested against the JSON Schema; a service
that accepts these documents must validate against the schema or add its own check, not rely
on the model alone.

**Snapshot.** `tests/contracts/fixtures/v1-baseline/` was refreshed in this change and
`ALLOWED_TIGHTENINGS` is empty. The three PRP-37 connector-manifest tightenings recorded above
are now part of the baseline.

## Amendment note (2026-11-23, PRP-99)

**Governance contracts A, additive inside `v1`.** No existing schema was tightened; every new
`allOf` member constrains only a new value (a new kind, role, setting key or state), and the
change passed the additive-only test with an empty `ALLOWED_TIGHTENINGS` before the snapshot
moved.

- `telemetry/v1`: `PayloadRef` gains the optional metadata-only members `interaction_id`,
  `capture_policy_id`, `capture_policy_version`, `detector_set_version`,
  `detected_categories` and `content_parts` (sizes only), documented as added in
  `schema_version` 1.2.0. No top-level property was added and every object stays closed. New
  `ContentEnvelope`: the transient opt-in content push, accepted only at the edge and never
  stored, published, logged or returned.
- New area `interactions/v1`: `DetectionFinding` (fragment, with `DetectedCategory`,
  `CredentialCategory`, `ContentPartKind`), `RedactedContent`, `InteractionRecord`,
  `CapturePolicy`, `InteractionAccessPurpose` (fragment) and `InteractionExportManifest`.
- New area `policy/v1`: `PolicyDefinition` (nine typed rule kinds, `params` pinned by
  `kind`, no expression field), `PolicyViolation`, `PolicyException`,
  `PolicyDecisionRequest` (no scope-shaped or content field), `PolicyDecisionResponse` and
  `EnforcementBinding` (with `EnforcementPoint`).
- New area `notifications/v1`: `NotificationChannel`, `NotificationSubscription` (with
  `NotificationEventClass`) and `NotificationDelivery` (no recipient and no body).
- `catalog/v1`: `AgentVersionApproval` and `AgentVersionApprovalState`; optional
  `AgentVersion.approval`. `query/v1`: keyword field `approval_state` (agent versions only).
- `connectors/v1`: six manifest write actions (`agent_version_approve`,
  `agent_version_suspend`, `capture_policy_change`, `governance_policy_publish`,
  `enforcement_mode_change`, `gateway_policy_apply`), mirrored by the Python SDK literal.
- `admin/v1` and `scope/v1`: eleven `connector_kind` values; `admin_kind`
  `notification_channel`, `notification_subscription` and `enforcement_binding` with body
  pins; role `interaction_investigator` (privileged, `expires_at` required);
  `approver_permission` `config.manage` and `govpolicy.manage`; `setting_key`
  `interaction_capture`, `notifications` and `enforcement` with their members. Core still
  refuses the new kinds and keys until the consuming PRP registers them.

**Open-ended enums.** `admin_kind`, `role`, `connector_kind`, `setting_key`,
`approver_permission`, the manifest write actions, `DetectedCategory`, `PolicyRuleKind`,
`EnforcementPoint`, `NotificationEventClass` and the other enums marked so in their
descriptions are open-ended: readers must tolerate unknown values.

**Stored content is secret-free by contract.** Only `ContentEnvelope` and `RedactedContent`
may carry text, and no schema references either, so content cannot be embedded in an event,
audit record, interaction record, violation, notification, export manifest or setting.
`RedactedContent` text (`$defs/secret_free_text`) is rejected by JSON Schema `not` patterns
when it contains a known credential format, and a credential finding must be `replaced`. The
Python mirror `check_secret_free_text` stays equal to the schema patterns. As with the other
conditionals, the generated Pydantic models do not enforce these rules: a writer of
`RedactedContent` must validate against the JSON Schema before it encrypts.

**Snapshot.** `tests/contracts/fixtures/v1-baseline/` was refreshed in this change and
`ALLOWED_TIGHTENINGS` is empty.

## Amendment note (2026-12-13, PRP-110)

Governance contracts B, additive inside `v1`. Nothing reads or writes the new shapes yet; the
consuming PRPs (PRP-114 to PRP-134) do.

- New area `estate/v1`: `UsageReport` (aggregates only, no per-user rows).
- New area `risk/v1`: `AiSystem`, `RiskTierDetermination`, `ImpactAssessment`, `Attestation`
  and `SystemCard`. The tier values are placeholders the customer records, never a legal
  classification made by the product.
- New area `incidents/v1`: `AlertRule`, `Incident`, `IncidentTimelineEntry` and `TicketRef`.
- `evaluation/v1`: `SafetyEvaluationRecord`. `policy/v1`: `RegistrationCheckRequest` and
  `RegistrationCheckResponse`.
- `catalog/v1`: entity `workload_identity`, relations `runs_as` and `entitled_to` with their
  `Entitlement` values, `ExternalLabel`, `LabelMapping`, `LineageEdgeExport`; optional
  `GroundingSource.external_labels`.
- `admin/v1` common: `person_id` (a person, never a service principal) and `record_pointer`.
- Enum values: policy rule kind `identity_entitlement`, `admin_kind` `label_mapping`, manifest
  write actions `lineage_push` and `ticket_create`, three recommendation kinds and nine
  `NotificationEventClass` values.

**Open-ended enums.** Every new enum that says so in its description is open-ended: readers
must tolerate unknown values.

**Loosened bounds.** The query `relations` filter accepts 12 relation types instead of 10, and
`NotificationSubscription.event_classes` accepts 25 classes instead of 16. Both bounds equal the
size of the enum they select from and must grow with it.

**Unknown, withheld and zero are different.** Counts and figures are null when unknown, never 0.
`UsageMetric.suppressed_below` marks a figure that exists but is withheld because the group is
too small; `value` is null in that case too.

**Rules the generated models do not enforce.** The conditional rules of these schemas (status
against timestamps, result against exit code, currency against unit, cloud against the prefix of
`domain_id`, and userinfo in asset references) exist in JSON Schema only. A writer must validate
against the JSON Schema or repeat the rule in core. PRP-110's completion note lists them.

**Snapshot.** `tests/contracts/fixtures/v1-baseline/` was refreshed in this change, after the
independent review, and `ALLOWED_TIGHTENINGS` is empty.

## Amendment note (2026-12-21, PRP-86)

Contracts for platforms (ADR-0010 D-1, D-3, D-4), additive inside `v1` apart from the two
pattern entries below.

**Platform dimension.** `CapabilityMatrixEntry.platform` and `DeploymentManifest.platform`
(`azure`, `aws`, `gcp`, `kubernetes`; absent means `azure`, row `schema_version` 1.2.0 when
set). `cloud` stays the data-boundary class and is described that way. Appended `allOf`
members constrain only documents that carry a new value: `cloud: government` requires
`platform: azure`; a non-Azure row or manifest names no `usgov`, `usdod`, `us-gov-` or
`us-dod-` region; an AWS row or manifest names no `cn-` region (the `aws-cn` partition is not
modelled); a non-Azure manifest uses neither `aks`/`appservice` nor `fabric`/`synapse`;
`eks` requires `aws` and `gke` requires `gcp`. New enum values: `hosting_profile` `eks`, `gke`,
`kubernetes`; `analytics_backend` `postgres`. An Azure row's id is unchanged
(`<service>.<feature>.<cloud>.<region>.<sku-or-any>`); a non-Azure row's id is prefixed with
`<platform>.`; the uniqueness key gains the platform.

**Allowed pattern changes (Clarification 2, owner decision D-4).** Recorded here because the
additive-only test cannot prove a regex looser, and listed in `ALLOWED_TIGHTENINGS`:

- `deployment/v1/capability-matrix-entry.schema.json`, `/properties/region`, `pattern`: was
  `^(\*|[a-z][a-z0-9]{2,39})$`, now `^(\*|[a-z][a-z0-9]{2,39}|[a-z]{2,15}(-[a-z0-9]{1,15}){1,3})$`.
- `deployment/v1/deployment-manifest.schema.json`, `/$defs/region`, `pattern`: was
  `^[a-z][a-z0-9]{2,39}$`, now `^([a-z][a-z0-9]{2,39}|[a-z]{2,15}(-[a-z0-9]{1,15}){1,3})$`.

Both keep the old pattern as one alternative verbatim, so they loosen only. An appended
conditional keeps the old pattern for Azure documents (platform absent or `azure`), so an Azure
row or manifest accepts exactly the region values it accepted before.
`tests/contracts/test_platform_dimension.py` checks every region value in the shipped capability
data and examples against old and new patterns, and every AWS Region code and Google Cloud
region listed by the providers on 2026-12-21
(https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-regions.html, 34 codes,
plus `sa-west-1` from the EKS, RDS, S3 and Secrets Manager endpoint pages;
https://docs.cloud.google.com/compute/docs/regions-zones, 43 regions). Neither provider page
gives a regex, so the hyphenated alternative is derived from the listed codes. This departs
from the empty allowlist of PRP-70 on purpose.

**Credential-reference kinds.** `CredentialReference.kind` gains `aws_secrets_manager`
(`secret_arn`), `gcp_secret_manager` (`secret_version_name`), `kubernetes_secret`
(`kubernetes_secret_name`, `kubernetes_secret_key`), `vault_kv` (`vault_mount`, `vault_path`,
`vault_key`) and `workload_identity` (`workload_identity_subject`). Appended `allOf` members give
each kind exactly its own members and keep the PRP-86 members off the two Azure kinds. Every new
member has an anchored, bounded pattern taken from the provider identifier documentation
observed on 2026-12-21 (cited in each description; where a page gives prose but no regex the
pattern is derived from the prose, and where the prose is silent the pattern is a stated
bound, not a vendor rule) and a `not` list that refuses known credential formats. Only the
commercial `aws` partition is accepted. `check_credential_reference_cloud` refuses the new kinds
on a Government document. Core accepts a new kind only when the deployment's `accepted_kinds`
includes it (default the two Azure kinds, until PRP-94 adds readers).
`NotificationChannel.endpoint_credential` and `hmac_credential` gain a third `anyOf` branch,
`$defs/secret_store_reference` (the four secret-store kinds; identities cannot hold an endpoint).
The admin no-credential-values walker accepts `secret_arn`, `secret_version_name`,
`kubernetes_secret_name`, `kubernetes_secret_key` and `vault_key` only on `CredentialReference`
and only while each keeps its pattern and its credential-format refusal.

**Identity wording (ADR-0010 D-3).** The principal-id pattern is unchanged; the description now
says the literal `entra` segment is a namespace label for every identity provider. No other
pattern in `admin/v1` changed.

**Snapshot.** `ALLOWED_TIGHTENINGS` holds the two region-pattern entries above for the
independent review. After the review accepts them, refresh
`tests/contracts/fixtures/v1-baseline/` and empty the allowlist in the same change.

## Amendment note (2026-12-28, issue 411)

Two patterns of `redacted-content.schema.json` `$defs/secret_free_text` (JWT and URL with userinfo) are
spelled differently, with no change to the texts they refuse. The old spelling could start at
every character of a long run, so 32,768 characters of `a` cost more than a second per part on
the write path. The new one enters a run once, at its left edge. It stays ECMA-262 compatible:
the JWT pattern has a lookahead and neither has a lookbehind.

`ALLOWED_TIGHTENINGS` holds the two pointers because the comparison sees any changed pattern as
a tightening. `tests/security/redaction_rule_sets/test_linear_time.py` compares both spellings
over generated texts. The username-only URL, `sig%3D` and the other variants of issue 389 are
covered by the PRP-101 detectors, not by these patterns, because refusing them here would be a
tightening of accepted text. Refresh the snapshot and empty the allowlist after review.
