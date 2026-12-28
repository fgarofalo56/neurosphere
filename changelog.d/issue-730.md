### Added
- At its first start the API writes the deployment owner's policy-store row: `admin` on the customer control domain and the registered domains, `domain_steward` on the registered domains, for 365 days. It runs once per owner, never changes an existing row and is audited. The owner is `owners` in `NS_AUTH_ROLE_MAPPINGS` on Entra and the new `NS_AUTH_OIDC_OWNER_SUBJECT` on OIDC; `NS_AUTH_OIDC_OWNER_DOMAINS` names domains before they are registered (issue 730).
- `python -m neurosphere_api.admin.identity.principal_id` prints a person's principal id from the deployment's settings (issue 730).
- `NS_AUTH_GROUPS_OVERAGE` set to `graph` looks up the groups of a person in more than 200 groups in Microsoft Graph with the API's managed identity, so `groups` entries of the Entra role mapping apply to them. Off by default; not yet run against a real tenant (issue 331).
- **People with a role from Entra** under Admin, Identity, and `GET /api/v1/admin/identity/claim-mapped-principals`: who used a role from the Entra role mapping in the last 30 days (issue 333).

### Changed
- An unknown environment variable that starts with `NS_AUTH_OIDC_` now stops an OIDC deployment from authorizing requests, with the reason `oidc_unknown_setting` (issue 742).
- A denial before a scope exists is audited once per minute for the same principal, code and reason, and the response waits at most two seconds for the record (issue 439).
- The claim mapping counter `applied` counts recorded grants instead of requests (issue 336).

### Fixed
- An OIDC deployment remembers the last selected domain, and a token with a numeric claim too large for a float gets 401 instead of 500 on both providers (issue 742).
- Two tokens issued to one person in the same second each get their `identity.claim_role_applied` record (issue 335).
- An unexpected error while the SIEM sink is built marks only `audit_siem` failed, with `audit_siem_build_failed` (issue 439).
