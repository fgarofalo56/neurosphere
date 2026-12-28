### Added
- Sign-in and token validation with one generic OpenID Connect provider, chosen with `NS_AUTH_PROVIDER=oidc` and configured by `NS_AUTH_OIDC_*`, on the API, the realtime gateway, the MCP server and the workers. Token roles and groups grant nothing. Refused in the Government cloud (PRP-93).
- The web application signs in with the same provider (authorization code with PKCE, session storage only) when `config.json` has an `identity` block of kind `oidc` (PRP-93).
- Claim profiles for Keycloak, checked against the 26.8.2 container, and for Amazon Cognito, which is unverified; a Keycloak compose fragment with its conformance suite; the runbook `identity-oidc` (PRP-93).

### Changed
- Entra stays the default and its token rules are unchanged; a golden test now pins them (PRP-93).
