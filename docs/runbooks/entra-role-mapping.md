# Entra role mapping: administrators from Entra (PRP-138)

This page is for the person who deployed NeuroSphere, signed in with Entra and got "Access
denied" on every Admin page. It explains how to let an Entra app role (or, optionally, an Entra
group) make someone a NeuroSphere administrator without a developer script.

Why the denial happens: the console shows Admin pages based on the `roles` claim of your ID
token, but the API decides from your access token and, without a mapping, only from the policy
store. A fresh deployment has an empty policy store, so every Admin API call answers 403.

## 1. What the mapping is, and what it is not

The mapping is one piece of deployment configuration, the setting `NS_AUTH_ROLE_MAPPINGS`. When
a request arrives with an Entra access token for this deployment's tenant and API audience, and
the token's `roles` claim (or `groups` claim) holds a value the mapping names, the API adds the
mapped NeuroSphere role to that request's scope.

- **Nothing is written to the policy store.** The role exists only while the token is valid.
  A mapped administrator who has no stored policy document does not appear in the principals
  list. **People with a role from Entra** on the same page shows them, with the last 30 days read
  from the audit record `identity.claim_role_applied`.
- **The role lasts as long as the token.** The mapped assignment expires at the token's `exp`.
  Nothing renews it except a new token from Entra.
- **No extra power.** A mapped `admin` holds exactly the normal `admin` permission set, the same
  as a stored admin, checked by the same route dependencies. There is no unrestricted bypass.
  Administrators do not approve content capture: that needs a second steward holding
  `action.approve`, which `admin` does not include.
- With no mapping configured (the default) token roles and groups change nothing at all.

## 2. The setting

`NS_AUTH_ROLE_MAPPINGS` is a JSON object on the API (not a secret: it holds identifiers only):

```bash
export NS_AUTH_ROLE_MAPPINGS='{"tenant_id": "<tenant guid>", "audience": "<api app id>", "entries": [{"id": "ns-admins", "claim": "roles", "value": "admin", "role": "admin", "domains": "all", "customer_control": true}]}'
```

| Field | Meaning |
|---|---|
| `tenant_id` | Must equal `NS_AUTH_TENANT_ID`. |
| `audience` | Must equal one of `NS_AUTH_AUDIENCES` (normally the API app's client id). |
| `entries[].id` | Your name for the entry, `^[a-z][a-z0-9-]{0,62}$`, unique. Shown in audit. |
| `entries[].claim` | `roles` (app role values, the default path) or `groups` (group object ids). |
| `entries[].value` | The app role value, or the group object id (a GUID) for `groups`. |
| `entries[].role` | One of `viewer`, `analyst`, `domain_steward`, `admin`, `security_auditor`. |
| `entries[].domains` | `"all"` (the control domain if flagged, plus every active registered domain) or a list of domain ids. |
| `entries[].customer_control` | `true` adds the reserved customer control domain, which every deployment-wide Admin page needs. |

Limits and failures:

- At most 32 entries. One claim value maps to exactly one role.
- Only the five roles above can be mapped. A role added later is not mappable until someone adds
  it on purpose.
- `"all"` is expanded by the server from the domain registry (cached for about 30 seconds), so
  domains registered later are covered and retired ones drop out. A domain that exists only in
  catalog data and was never registered is not covered. At 1000 or more active domains an `all`
  entry is refused (503 `role_mapping_domain_overflow`) rather than granting a partial scope.
- An explicit list of domain ids is not checked against the domain registry: a listed domain
  stays in the mapped role after it is retired, until the list is edited. Use `"all"` when the
  role should follow the registry.
- The mapping is bound to the tenant and audience it names. A token of another tenant, another
  audience, an app-only token (no `scp`) or a development issuer outside local mode maps
  nothing. A copy of the setting on another deployment grants nothing there.
- Startup failures (the `authz` component is not ready and protected routes answer 503):
  - `role_mapping_invalid`: malformed JSON, an unknown key, an unknown role, a duplicate entry id,
    one value mapped to two roles, a `groups` value that is not a GUID, or a domain id of another
    cloud or customer.
  - `role_mapping_binding_mismatch`: `tenant_id` or `audience` does not match the deployment's
    `NS_AUTH_TENANT_ID` / `NS_AUTH_AUDIENCES`.

Where to set it: on the hosted demo deployment it is the Bicep parameter `entraRoleMappings`
(the same object). Save the JSON object to a file under `temp/` and pass it to
`scripts/gates/hosted_demo.py plan` and `deploy` with `--entra-role-mappings-file <path>`; the
script refuses a file the API would not accept, or one whose `tenant_id` and `audience` differ
from `--entra-tenant-id` and `--entra-client-id`, before any Azure call. For Helm and
`infra/appservice` deployments the setting is documented here only; no chart value or
template parameter exists yet, so set it as an API environment variable yourself.

### Deployment owners (issue 540)

An optional top-level `owners` list names the people who own the deployment:
`"owners": [{"object_id": "<user object id>"}]`. A listed person holds every role on every
domain without further setup: `viewer`, `analyst`, `domain_steward`, `admin` and
`security_auditor`, each over every active registered domain (re-read about every 30 seconds, so
a domain created later is covered) plus the customer control domain. The document may hold only
`owners` (no `entries`).

- The match is on the verified token's object id (`oid`), for a delegated user token of the
  mapping's tenant and audience only. An app-only token never matches. Object ids are written
  as GUIDs, at most 8 owners, no duplicates.
- Owner roles are mapped roles like any other: they exist only while the token is valid (they
  expire at the token's `exp`), are not stored, and are audited as `identity.claim_role_applied`
  with claim kind `owner`. Removing the object id from the list removes them at the next token.
- There is still no wildcard or superuser permission. The owner holds the union of the five role
  permission sets and nothing more. `interaction_investigator` is not part of it: it stays a
  stored, time-bound assignment of at most 7 days.
- Owners still need a second person. Approvals compare the pseudonymous principal id of the
  maker with the reviewer, so holding steward, admin and auditor together does not let anyone
  approve their own action intent, review item or policy exception. Self-approval is pinned off
  for every review kind; a stored review policy that says otherwise is read as "forbidden" and
  the API refuses to store one.
- The mapped roles count at the API only. The action executor and the reviewer check read the policy
  store, so the API also writes each owner one policy-store row at its first start (issue 730).
  [identity-admin.md](identity-admin.md#1-the-first-administrator) says what it holds and how a second
  person gets a row. Taking an owner off the list does not remove that row: another administrator
  removes it.
- Failures use closed reason codes: `invalid_owners`, `too_many_owners`, `invalid_owner_entry`,
  `invalid_owner_object_id`, `duplicate_owner`.

On the hosted demo pass the ids with `--entra-owner-object-ids <id>,<id>` (merged into the
mapping file when `--entra-role-mappings-file` is also given, otherwise an owners-only mapping
bound to `--entra-tenant-id` and `--entra-client-id`). The script validates them before any Azure
call and never prints them. Sign out and in again after a change so the new token is used.

## 3. The Entra step

The mapping only says "the `admin` app role means NeuroSphere admin". Entra decides who holds
that app role.

### With the script

`scripts/gates/entra_admin_mapping.py` reads and changes only the API app registration and its
service principal, through Microsoft Graph with your own `az` sign-in. It never runs a deployment
and never prints a token, a secret or a user, group or service principal object id.

First look, with Graph reads only (the default subcommand, nothing changes):

```bash
python scripts/gates/entra_admin_mapping.py plan --cloud commercial --app-id <api-app-id> --tenant-id <tenant-id> --assign-user <your-upn>
```

It prints the app role values before and after, and whether the user (or the group, with
`--group-object-id <guid>`) already holds the `admin` app role. Then apply:

```bash
NS_LIVE_APPROVED=1 python scripts/gates/entra_admin_mapping.py apply --cloud commercial --app-id <api-app-id> --tenant-id <tenant-id> --approve entra-app --assign-user <your-upn>
```

`apply` refuses unless both `NS_LIVE_APPROVED=1` and `--approve entra-app` are given, and refuses
when the active `az cloud show` does not match `--cloud` (`commercial` is `AzureCloud`,
`government` is `AzureUSGovernment`; each talks only to its own Graph host). It adds the `admin`
app role when missing (allowed member type `User` only), assigns exactly one user
(`--assign-user`, object id or UPN) or group (`--group-object-id`), prints what it changed, and
prints the `NS_AUTH_ROLE_MAPPINGS` value and the `entraRoleMappings` parameter to use. Running it
again finds nothing to do and sends no write. If the app has no service principal in the tenant
yet, the script stops and tells you; it does not create one.

### By hand (Entra admin center)

1. App registrations, open the API app, App roles: make sure a role with value `admin` is enabled
   with allowed member types "Users/Groups" (Graph value `User`, the one the script sets; Microsoft
   Graph documents `User` as assignable to users and groups, and only direct members of an
   assigned group get the role). Create it if missing.
2. Enterprise applications, open the same app, Users and groups, Add user/group: pick the person
   (or group) and the `admin` role, then Assign.
3. Put the mapping value from section 2 on the API, with your tenant id and API app id, and
   restart the API.

## 4. Who can now create administrators

Anyone who can assign the app role in Entra can make a NeuroSphere administrator: owners of the
app registration or enterprise application, and holders of the Application Administrator or
Cloud Application Administrator directory roles (and Global Administrator). Review who holds
those before you turn the mapping on. The Entra role mapping panel in the console says the same.

## 5. Groups

- Assigning a group to an app role needs at least Microsoft Entra ID P1. On a tenant without it,
  Graph refuses; the script says so in plain words and suggests `--assign-user`. (UNVERIFIED: the
  exact Graph error text for that refusal; the script recognises it by keywords and, if it
  cannot, still names P1 as the likely cause.)
- Users in a group assigned to the app role receive the app role in the `roles` claim, so a
  `roles` entry is all you need. That is the recommended path.
- A `groups` entry instead reads the token's `groups` claim, which needs the API app to emit
  group claims (for example "Groups assigned to the application"; direct membership only).
- Group overage: when a user is in more than 200 groups, Entra leaves `groups` out of the token
  and sends an overage indicator instead. By default NeuroSphere then applies no `groups` entry (app
  role entries still apply), makes no Microsoft Graph call, counts it as `groups_overage`, and
  `GET /api/v1/me/access` reports `groups_overage: true`. Use an app role for those users, or turn on
  the lookup below.

### Look up the groups in Microsoft Graph (off by default)

Set `NS_AUTH_GROUPS_OVERAGE` to `graph` on the API. For a token with a group overage the API then asks
Graph for the person's groups with its own managed identity and applies the matching `groups`
entries. The live check is OPEN: nobody has run this against a real tenant.

1. Grant the API's managed identity the Graph application permissions `User.ReadBasic.All` and
   `GroupMember.Read.All`. Microsoft lists them as the least privileged for
   [getMemberObjects](https://learn.microsoft.com/graph/api/directoryobject-getmemberobjects) on
   another user, read on 2026-12-28. That they are enough in your cloud is UNVERIFIED.
2. If the identity is user-assigned, set `NS_AUTH_GRAPH_CLIENT_ID` to its client id.
3. Allow the API to reach `graph.microsoft.com`, or `graph.microsoft.us` in Government. No other Graph
   host is used, and the address inside the token is ignored.

What to know before you turn it on:

- The answer includes groups the person is in through another group. If the token normally carries
  only groups assigned to the application, or direct membership, the lookup can match more.
- An answer is kept in memory until that token expires, and a failure for one minute.
- When the lookup fails, no `groups` entry applies and the audit trail gets one
  `identity.groups_overage_unresolved` record for that token with the reason: `graph_forbidden`,
  `graph_token_unavailable`, `graph_timeout`, `graph_unavailable`, `graph_object_id_invalid`,
  `graph_result_invalid`, `graph_result_incomplete` or `graph_result_too_large` (over 10000 ids or
  1 MiB). Whether Graph ever answers in pages here is UNVERIFIED; such an answer is refused as
  incomplete.
- The setting stops the `authz` component with `groups_overage_local_unsupported` when `NS_ENV` is
  `local`, and with `groups_overage_provider_unsupported` on an OIDC deployment.

## 6. Revocation

- Remove the app role assignment (or the group membership) in Entra. Access ends when the
  person's current access token expires, because the next token carries no mapped value. The
  token lifetime is set by the tenant (UNVERIFIED: the Entra default of about one hour).
- To end it at once, revoke the principal in the console (Admin, Identity) or with
  `POST /api/v1/admin/identity/principals/{principal_id}/revocation`; revocation is checked
  before any mapping. See [identity-admin.md](identity-admin.md#6-revoking-a-principal).

## 7. First admin on a new deployment, with no script

1. In Entra, do section 3 "By hand", assigning yourself the `admin` app role.
2. Set `NS_AUTH_ROLE_MAPPINGS` on the API as in section 2 and restart it. Check readiness: if the
   `authz` component reports `role_mapping_invalid` or `role_mapping_binding_mismatch`, fix the
   value.
3. Sign out of the console and sign in again, so both the ID token and the access token are new.
4. Open Admin, Identity, "Your access": you should see `admin` with source `entra_app_role` and
   `customer_control` true. The Admin pages now load.
5. Register your first domain. It is covered by the `all` entry within about 30 seconds.
6. Before anyone proposes or approves an action, both people need a policy-store row: the API ignores
   mapped roles there. Name yourself in `owners` for yours, and follow
   [The second person](identity-admin.md#the-second-person) for the other.

## 8. Display roles and API roles

The console decides which navigation entries to show from the roles and permissions the API
derived for your access token (`/api/v1/me/access` and `/api/v1/me/domains`), not from the
`roles` claim of the ID token (issue 540). Each entry names the permission its page needs, so
a page whose API would answer 403 is not listed. The ID token claim is still used for the
account label only. Hiding an entry is not authorization: a deep link still reaches the page
and the API still decides.

The forbidden state on Admin pages names the missing permission and links to "Your access",
which shows what the API sees. For example a plain `admin` role does not hold `audit.read`,
`evidence.read` or `catalog.curate`, so Audit, Compliance and the review queue are not listed
for that role alone; a deployment owner holds the auditor and steward roles as well and sees
them.

## 9. Commercial and Government

Commercial and Government are separate deployments with separate tenants, app registrations and
mappings. A mapping names one tenant and audience, and a token of the other cloud is already
refused before any mapping is read, so a mapping never crosses clouds. Run the script with the
matching `--cloud` and an `az` session in that cloud; it refuses a mismatch.

## 10. Live gate and open items

Live gate G-138 is OPEN until an operator runs `apply` and then `verify` against a deployed API
and the evidence is recorded:

```bash
NS_LIVE_APPROVED=1 uv run python scripts/gates/entra_admin_mapping.py verify --cloud commercial --app-id <api-app-id> --tenant-id <tenant-id> --base-url https://<api-host>
```

`verify` holds a token in memory only, calls `GET /api/v1/me/access` and
`GET /api/v1/admin/system/status`, and writes status codes, role names and sources and timestamps
to `docs/evidence/PRP-138/`. Without `NS_LIVE_APPROVED=1` it reports the gate OPEN (exit 2).
UNVERIFIED: that `az account get-access-token` can obtain a token for the API app in your tenant
(the Azure CLI may not be pre-authorised for it); when it cannot, `verify` prints a manual
browser check and the gate stays OPEN (exit 3).

- A Government run is a separate OPEN gate and is never satisfied by a Commercial one.
- Helm and `infra/appservice` wiring of the setting is not done.
- This mapping is an access control feature. It makes no FedRAMP or other compliance claim.

## 11. Rollback

Unset `NS_AUTH_ROLE_MAPPINGS` and restart the API. Every scope is then derived from the policy
store alone, as before. Mapped roles were never stored. A row the API wrote for a listed owner stays
until another administrator removes it. Remove the Entra
app role assignments too if they should no longer drive the menu.
