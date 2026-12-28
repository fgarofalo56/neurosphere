# Identity admin: who has access, and changing it

The identity admin API (PRP-39) lets an administrator see who has access and change it without
Cosmos access: role assignments, domain memberships and resource-scoped grants, plus revoking a
principal. Every change is authorized, audited and versioned. There is no unrestricted bypass:
no role, header or flag skips a check.

The console page for this API arrives with PRP-53. Until then, call the API with a bearer token.

## 1. The first administrator

The API needs an existing administrator before it accepts a change, and administrators cannot change
their own access. So the deployment names an owner, and the API writes the owner's row when it
starts (issue 730).

| Provider | Setting that names the owner |
|---|---|
| Entra | `owners` in `NS_AUTH_ROLE_MAPPINGS`, see [entra-role-mapping.md](entra-role-mapping.md) |
| OIDC | `NS_AUTH_OIDC_OWNER_SUBJECT`, see [identity-oidc.md](identity-oidc.md#the-first-administrator) |

The row holds two assignments, both valid for 365 days:

| Assignment | Role | Domains |
|---|---|---|
| `first-admin-bootstrap-admin` | `admin` | the customer control domain and the ordinary domains |
| `first-admin-bootstrap-steward` | `domain_steward` | the ordinary domains |

The ordinary domains are those registered and active at that moment, plus the ones listed in
`NS_AUTH_OIDC_OWNER_DOMAINS` on OIDC. With none, only the first assignment is written. `admin` lets
the owner manage access. `domain_steward` lets the owner propose or approve an action: the action
executor and the reviewer check read the policy store only, so a role that comes from Entra does not
count there.

It happens once per owner. The API leaves an existing row alone, never adds a domain or renews an
expiry, and does not bring back a row an administrator removed. An owner who is revoked at that
moment gets no row. The log says `first administrator bootstrap` with the outcome (`row_written`,
`row_exists`, `owner_revoked` or `already_ran`) or with a reason code when it failed; after a failure
the next start tries again. The audit trail has the operation `policy.first_admin_bootstrap` by the
actor `first-admin-bootstrap`.

### The second person

Actions need a maker and an approver, and nobody can be both. The owner adds the second person:

Find the second person's principal id. Run this where the API runs, with their Entra object id or
their OIDC subject. It reads the API's settings, prints the id and changes nothing:

```bash
python -m neurosphere_api.admin.identity.principal_id <object-id-or-subject>
```

Make them a member of the domain with
`PUT /api/v1/admin/identity/principals/{principal_id}/domain-memberships/{domain_id}`:

    {
      "schema_version": "1.0.0",
      "op": "add",
      "principal_id": "<principal id>",
      "domain_id": "<domain id>",
      "reason": "second_person"
    }

Then give them `domain_steward` with
`PUT /api/v1/admin/identity/principals/{principal_id}/role-assignments/second-steward`. Send the
`ETag` of the previous answer as `If-Match`:

    {
      "schema_version": "1.0.0",
      "op": "assign",
      "principal_id": "<principal id>",
      "assignment_id": "second-steward",
      "role": "domain_steward",
      "domain_ids": ["<domain id>"],
      "reason": "second_person"
    }

Now either of them can make a change and the other can approve it.

Also give a second person `admin` on the customer control domain and on your domains, with an
`expires_at`, before the owner's row expires. Only another administrator can renew the owner's row or
add a domain to it. On Entra the owner's mapped roles cover new domains at the API: the owner gives
the second person `admin` and `domain_steward` on the new domain, and the second person then adds it
to the owner's row.

### With the operator script (local and hosted demo)

`make grant-operator` still works for the sandbox. It writes a time-bound `admin`
assignment over the sandbox domains, including the customer-control domain, so that admin holds
customer-wide `policy.manage`.

```bash
make grant-operator OPERATOR_OID=<object-id> OPERATOR_ROLE=admin
```

The script needs `NS_AUTH_TENANT_ID` (see [operations.md](operations.md)) and takes Entra object ids
only. Everything after this uses the API.

Since PRP-138 an Entra app role (or group) can also make someone an administrator
through the deployment setting `NS_AUTH_ROLE_MAPPINGS`, with nothing written to the policy
store. See [entra-role-mapping.md](entra-role-mapping.md) for the setting, the Entra step,
revocation and the first-admin walkthrough.

## 2. Routes

All routes are under `/api/v1/admin/identity`. Principals are named only by their pseudonymous
canonical id (`<cloud>:<customer>:entra:person:p-<64 hex>`); names, e-mail addresses, UPNs and
raw object ids are never accepted or returned.

| Method | Path | Permission |
|---|---|---|
| GET | `/principals?limit=&cursor=` | `policy.manage` |
| GET | `/principals/{principal_id}` | `policy.manage` |
| GET | `/claim-mapped-principals` | `policy.manage` on the customer control domain |
| PUT, DELETE | `/principals/{principal_id}/role-assignments/{assignment_id}` | `policy.manage` |
| PUT, DELETE | `/principals/{principal_id}/domain-memberships/{domain_id}` | `policy.manage` |
| PUT, DELETE | `/principals/{principal_id}/grants/{grant_id}` | `policy.manage` |
| POST, GET, DELETE | `/principals/{principal_id}/revocation` | `revocation.manage` |

Request bodies are the `admin/v1` contracts: `RoleAssignmentChange` (`op: assign`),
`DomainMembershipChange` (`op: add`), `ResourceGrantChange` and `RevocationRequest`. Removes
take an optional `?reason=<reason_code>`; every reason is a snake_case code, never free text.

## 3. What an admin may change

For every write, in this order (each refusal is a 403 with a reason code and an audit record,
and nothing is written):

1. The target is in your own cloud and customer (`cross_scope_target`).
2. It is not your own policy document (`self_modification_forbidden`). Ask another admin.
3. You hold `policy.manage` on every domain the change names, including the domains of an
   assignment you replace or remove and the domain that owns a granted resource
   (`target_out_of_scope`). `grant.write` is not enough for a resource grant.
4. Assigning or removing `admin` or `security_auditor`, and any change on the customer-control
   domain, needs customer-wide `policy.manage` (`customer_scope_required`).
5. Privileged roles must carry `expires_at`, and every grant must carry `expires_at` and a
   reason; an expiry in the past is refused (422).

The list and detail views show only principals with a membership or assignment in a domain you
manage, and only those domains' entries.

## 4. Concurrent edits

`GET /principals/{principal_id}` returns an `ETag`. Send it as `If-Match` on every change to an
existing principal. A missing `If-Match` is 422 with reason `precondition_required`; a stale one
is 409 `stale_version` (re-read and retry). Creating the first entry for a new principal sends no
`If-Match`. Each accepted change advances the policy version; the replica that served it applies
the new scope at once, and every other replica within the policy cache TTL (30 seconds).

## 5. Audit

Each change writes a `before` record, the change, then an `after` record on the audit chain of
every domain it names (`policy.role_assign`, `policy.role_remove`, `policy.membership_add`,
`policy.membership_remove`, `policy.grant_put`, `policy.grant_remove`). Revocation records
(`principal.revoke`, `principal.revoke_lift`) go to the customer chain
`<customer>.identity-admin`. Refusals are recorded as denied attempts.

## 6. Revoking a principal

`POST /principals/{principal_id}/revocation` with `mode`:

* `issued_before`: every token issued at or before the revocation (plus 60 seconds of clock
  skew) is refused. The principal may sign in again; disabling the account is an Entra action.
* `until_lifted`: every token is refused, including ones issued later, until an admin lifts it
  with `DELETE /principals/{principal_id}/revocation`. Tokens from before the block stay
  refused after the lift. A block never expires on its own.

Revocation is bounded by `NS_REVOCATION_TTL_SECONDS` (default 60), not instant: the replica that
revoked refuses at once and closes the principal's push sessions; other replicas refuse within
the bound reported as `propagation_bound_seconds`. A revocation store outage is 503, never an
allow. Revoking needs `revocation.manage` in any domain (an admin of one domain may revoke any
principal of the same customer, because revocation only removes access).

## 7. Turning it off or rolling back

Do not grant `policy.manage` and every write route denies. To roll back the code, lift every
`until_lifted` block first. Plain `issued_before` entries keep the PRP-06 document shape, but a
block, and an entry that was lifted, carry fields code from before PRP-39 does not know: it reads
them as invalid and refuses that principal (502) until retention removes a lifted entry. A block
has no retention, so an unlifted block keeps that principal locked out after a rollback.

## 8. Settings

The API uses `NS_AUTH_POLICY_CONTAINER` (the policy container
derivation reads) and the existing `NS_REVOCATION_TTL_SECONDS`,
`NS_REVOCATION_RETENTION_SECONDS` and `NS_REVOCATION_CLOCK_SKEW_SECONDS`.
