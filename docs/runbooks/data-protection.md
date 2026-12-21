# Data protection: holds, data-subject requests, residency and keys

This runbook is for the records officer, the privacy lead and the operator. It covers what the
admin page `/admin/lifecycle` does, how an operator turns on execute mode and rolls it back, which
reads are audited, where data residency is enforced and where it is only a label, how to turn on
customer-managed keys, and what stays open. The mechanics of the lifecycle role itself are in
[lifecycle.md](lifecycle.md).

This runbook describes mechanics only. It makes no compliance, adequacy, validation or
authorization claim. Retention periods, data classification, the legal-hold process and the lawful
basis for any erasure are customer inputs (gate G06, OPEN).

## What the lifecycle page does and does not do

The page needs customer-level `lifecycle.manage` (the admin role on the customer control domain).
A caller without it sees the forbidden state and the API answers 403 with a denial record.

It shows the worker mode in a banner that stays on screen, the retention policy state, the number
of waiting requests and active holds, a table of holds, a table of requests and a read-only
residency card.

- Placing a hold needs a reason code and at least one selector: target kind, record id, subject id
  or data class. The confirm dialog lists the exact selectors and the effect (it blocks deletion
  and expiry of matching records). The hold appears in the table after the API has read it back
  from the store. Releasing a hold needs a typed confirmation.
- A request is an erasure of a subject, a pseudonymization or a deletion. Dry run is on by default.
  Turning it off asks for the action to be typed back. The response says whether the request was
  deduplicated: a real request and a dry run of the same target are separate jobs, and two
  identical real requests collapse into one.
- The tables show the action, the target kind and container, and a 12-character digest of the
  subject id. They never show a subject id, a record id or a record body, and the audit records of
  these routes hold the same digests.
- Pseudonymization is shown as pseudonymization: identifying fields are removed and the record
  remains. It is never labelled as deletion.

The page only submits requests. It never deletes anything itself, and it cannot change the worker
mode: `NS_LIFECYCLE_MODE` is an operator setting. While the worker is in dry run mode a real
request is decided and audited, and nothing is deleted.

Out of scope here: a data-subject export route (the engine's export returns record bodies and has
no API route; adding one is a separate privacy decision), copilot conversations as a lifecycle
target, and scheduled expiry sweeps. Held interaction content can still be exported through the
audited interaction export.

## Interaction content

Captured interaction content has the data class `interaction_content`. One lifecycle record is one
interaction, made of its index record and its encrypted content blob, and the two are handled
together: a delete removes the blob first and then the index record, and a pseudonymization removes
the blob (encrypted content cannot be pseudonymized in place) and clears the subject from the
index record. A legal hold on the data class, on the record or on the subject stops all of it. An
erasure request for a subject is deferred while any hold covers one of that subject's records.
Outcomes carry reasons and effects, never content.

## Switching execute mode on and rolling it back

Deleted data cannot be restored by NeuroSphere. Recovery is from backup or disaster recovery,
described in `docs/ops/dr-runbook.md`.

1. Run the requests you intend in dry run and read each outcome (`reason`, `governing_rule`,
   `blocked_by`, `effect`). A hold shows as `blocked_by` legal hold.
2. Confirm the retention policy state on the page is set and is the one the records officer
   approved, and that the holds table is current.
3. Set `NS_LIFECYCLE_MODE=execute` on the lifecycle worker and on the API, then restart both. The
   banner now reports execute mode.
4. Submit the real request, type the action when asked, and read the outcome back.

To roll back, set `NS_LIFECYCLE_MODE=dry_run` (or remove `lifecycle` from `NS_WORKER_ROLES`) and
restart the worker. Requests already queued stay queued.

A hosted execute-mode erasure with evidence has not been run and is reported OPEN. A local run
against the compose emulator with synthetic data is the only evidence this build has.

## Audit retention

Audit records are retained indefinitely by design: the audit container has no time to live, and
immutability is lifecycle rule 1 (the audit store is never a lifecycle target). The audit chain is
hash-linked and append-only in the application; it is not a write-once storage product. Moving old
audit data to an archive tier is a customer storage option and is not configured here.

## Which reads are audited

A read that is allowed appends one record with the actor, the operation, the domains read and the
result count. It never holds search terms, requested ids or returned rows. The routes covered by
this work are catalog entity get and list, lineage neighbours and impact, catalog export and
recertifications, map viewport, search, neighbourhood and impact, replay trace list and detail, and
saved-report list and read. Report runs keep the report service's own record.

A failed or missing audit store is logged and counted and never blocks a read: a read is not a
change.

The test `tests/security/authz/test_read_audit_coverage.py` enumerates every route of the running
application. A route that holds a read permission must use the allowed-read audit or sit in the
exemption list with a reason. Routes the list marks as follow-up are not yet audited on allowed
reads.

## Data residency

Set `NS_RESIDENCY_APPROVED_REGIONS` to a comma-separated list of ARM region names (for example a
short list of two regions). Unset, nothing is enforced and
`GET /api/v1/admin/platform/residency` reports `policy: unset`.

Where it is enforced: creating a domain. A region outside the list is refused with 422 and reason
`residency_region_not_approved`. A Government domain with a region that does not start with
`usgov` or `usdod`, or a Commercial domain with one that does, is refused with reason
`residency_region_wrong_cloud`. The check lives in the domain administration core and runs on
every create, including the control domain, so it does not depend on the route. A refusal stores
nothing and the audit record names the domain and the reason code, never the region list. A value
that is set but names no valid region refuses every region rather than switching enforcement off.

Where it is only a label: ingest events carry no region and connector configurations bind domains,
not regions, so a write-time check on ingest and connectors is not built (follow-up). Existing
domains outside the list are reported as `within_policy` false and are never changed or retired.
The residency report also lists the interaction content storage account, with its region reported as
not known: the capture setting stores the account resource id, and a resource id carries no region.

## Customer-managed keys

Platform-managed keys stay the default. Every key parameter defaults to empty, and with the
defaults the compiled templates are unchanged apart from the new parameters (a test compares each
module with its pre-change form). The parameters are on the modules under `infra/bicep/modules`
and are passed through by `main.bicep`.

| Service | Parameters | Notes |
|---|---|---|
| Cosmos DB | `cosmosCmkKeyName`, `cmkKeyVaultUri`, `cmkIdentityId` | Versionless key URI; the identity needs get, wrapKey and unwrapKey on the key. |
| Storage | `storageCmkKeyName`, `cmkKeyVaultUri`, `cmkIdentityId` | A key set at account creation needs a user-assigned identity. The key version is omitted unless set. |
| Event Hubs | `eventHubsCmkKeyName`, `eventHubsSkuName`, `cmkKeyVaultUri`, `cmkIdentityId` | Premium or Dedicated only, and new (empty) namespaces only. A key on any other SKU fails the deployment. |
| Azure AI Search | `searchCmkEnforcement` | The pinned API version has no service-level key property. This only makes the service refuse objects without a customer key. Keys are set per index in the data plane. |

Rules:

- The key vault needs soft delete and purge protection. The identity is user-assigned; no
  system-assigned path is offered. A key name without a vault URI or an identity fails the
  deployment with a reason that names the missing parameter.
- Storage, Event Hubs and Search keys are refused in Azure Government with reason
  `cmk_unverified_in_government`, because their Government availability was not verified. Cosmos
  DB is allowed there.
- Turning a key on for an existing account is an operator change with its own provider-side
  effects (key access, rotation, possible downtime). This work never does it, and reverting the
  change does not undo a key an operator already set. The `infra/demo` and `infra/appservice`
  templates are not changed.

OPEN: a deployment against a real key vault key, the Azure Government availability check, a
`what-if` of the changed modules, whether the Event Hubs key version is optional, and per-index
Search keys.

## FIPS

FIPS posture is inherited from the Azure services NeuroSphere runs on and from the customer's
choice of cloud and region. The application makes no FIPS claim and does not assert a validated
module.

## Settings and variables

| Variable | Meaning |
|---|---|
| `NS_LIFECYCLE_MODE` | `dry_run` (default) or `execute`, on the worker and the API. |
| `NS_RESIDENCY_APPROVED_REGIONS` | Approved ARM region names, comma separated. Unset means no enforcement. |

## Open gates

- Hosted execute-mode erasure with evidence (operator approved, `NS_LIFECYCLE_MODE=execute`).
- Customer inputs of G06: retention policy and the legal-hold process.
- A live key deployment, the Government availability check and a what-if of the key parameters.
- Measured cost of the added read-audit records on busy routes.
- A real-stack walk of `/admin/lifecycle`.
