### Added
- At its first start the API writes the deployment owner's policy-store row: `admin` on the customer control domain and the registered domains, `domain_steward` on the registered domains, for 365 days. It runs once per owner, never changes an existing row and is audited. The owner is `owners` in `NS_AUTH_ROLE_MAPPINGS` on Entra and the new `NS_AUTH_OIDC_OWNER_SUBJECT` on OIDC; `NS_AUTH_OIDC_OWNER_DOMAINS` names domains before they are registered (issue 730).
- `python -m neurosphere_api.admin.identity.principal_id` prints a person's principal id from the deployment's settings (issue 730).

### Changed
- An unknown environment variable that starts with `NS_AUTH_OIDC_` now stops an OIDC deployment from authorizing requests, with the reason `oidc_unknown_setting` (issue 742).

### Fixed
- An OIDC deployment remembers the last selected domain, and a token with a numeric claim too large for a float gets 401 instead of 500 on both providers (issue 742).
