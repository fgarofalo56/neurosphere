# Sign-in with a generic OIDC provider

A deployment signs people in with Microsoft Entra ID unless you tell it otherwise. This page is for
a deployment on AWS, GCP or your own Kubernetes cluster that uses Keycloak, Amazon Cognito or
another OpenID Connect provider.

A deployment has exactly one provider. OIDC is refused when `NS_CLOUD` is `government`.

## What works today

| Case | State |
|---|---|
| Keycloak 26.8.2, realm from this repository | tested against the container on 2026-12-28 |
| Keycloak realm run by a customer | OPEN, not tried |
| Amazon Cognito | UNVERIFIED: built from documentation, tested with locally signed tokens only |
| A Google identity provider | not offered |

One gap stops a new OIDC installation from being usable without help: outside `NS_ENV=local` the
pseudonym key still has to come with an Azure Key Vault reference. Other secret stores arrive with
PRP-94.

## Choose the tenant label once

`NS_AUTH_OIDC_TENANT_LABEL` is part of every principal id, together with the subject claim. If you
change the label (or the subject claim, or `NS_AUTH_PSEUDONYM_KEY`) after go-live, every person and
service gets a new id. Their roles, grants, revocations and audit history stay with the old id.
Treat such a change as a new tenant.

Use a subject claim the provider never reuses or edits. `sub` is right for Keycloak and Cognito. An
email address or user name is not.

## API and worker settings

Set the same values on the API and on the workers.

| Variable | Required | Meaning |
|---|---|---|
| `NS_AUTH_PROVIDER` | yes | `oidc`. Unset or `entra` means Entra |
| `NS_AUTH_OIDC_ISSUER` | yes | the exact `iss` value, https (http only when `NS_ENV` is `local`) |
| `NS_AUTH_OIDC_JWKS_URI` | yes | the key URL, on the issuer's origin |
| `NS_AUTH_OIDC_JWKS_ALLOWED_ORIGIN` | no | one other origin the key URL may use, for example `https://keys.example.com` |
| `NS_AUTH_OIDC_AUDIENCE_MODE` | no | `aud` (default) or `client_id` |
| `NS_AUTH_OIDC_AUDIENCES` | in `aud` mode | comma list of accepted audiences, no wildcard |
| `NS_AUTH_OIDC_CLIENT_ID_CLAIM` | in `client_id` mode | the claim that names the client |
| `NS_AUTH_OIDC_CLIENT_IDS` | in `client_id` mode | comma list of accepted client ids |
| `NS_AUTH_OIDC_TENANT_LABEL` | yes | lower-case letters, digits, `.`, `_` and `-` |
| `NS_AUTH_OIDC_TENANT_CLAIM` | no | when set, the token must carry this claim with exactly the label |
| `NS_AUTH_OIDC_SUBJECT_CLAIM` | yes | usually `sub` |
| `NS_AUTH_OIDC_REQUIRED_CLAIMS` | no | comma list of `name=value` pairs a token must carry |
| `NS_AUTH_OIDC_REQUIRE_NBF` | no | `true` (default) refuses a token without `nbf` |
| `NS_AUTH_OIDC_IDENTITY_TYPE_CLAIM` | no | claim that tells services from people |
| `NS_AUTH_OIDC_APP_IDENTITY_VALUES` | with the claim above | values that mean a service |
| `NS_AUTH_OIDC_ROLES_CLAIM`, `NS_AUTH_OIDC_GROUPS_CLAIM`, `NS_AUTH_OIDC_SCOPES_CLAIM` | no | copied from the token. Roles and groups never grant access. The scopes claim is needed for MCP |
| `NS_AUTH_OIDC_OWNER_SUBJECT` | no | the subject of the deployment owner, who becomes the first administrator (see below) |
| `NS_AUTH_OIDC_OWNER_DOMAINS` | no | comma list of the domain ids the owner will work in |
| `NS_AUTH_OIDC_LEEWAY_SECONDS` | no | clock difference allowed, 60 by default, at most 300 |

A claim is a top-level name (`groups`, `cognito:groups`) or a parent and a member
(`realm_access.roles`). Other shapes, such as names that are URLs, are refused.

`NS_AUTH_TENANT_ID` and `NS_AUTH_AUDIENCES` are ignored. `NS_AUTH_ROLE_MAPPINGS` is refused.

Only RS256 is accepted. The API never reads the provider's discovery document. Save it once and let
the helper print the settings; it makes no network call:

```bash
uv run python -m neurosphere_core.auth.oidc.describe openid-configuration.json --profile keycloak
```

### Workers

`NS_WORKER_OBJECT_ID` is the subject your provider gives the worker's own client. For the worker to
have the same id when it calls the API, map a claim that marks services
(`NS_AUTH_OIDC_IDENTITY_TYPE_CLAIM`). Without it the API counts every caller as a person, and the
two ids differ.

### MCP

`NS_MCP_AUDIENCES` lists the audiences of the MCP server, or its client ids in `client_id` mode.
None of them may also be accepted by the REST API. Tokens need the scope `mcp.invoke`.

## The first administrator

Token roles grant nothing here, so the API writes the first administrator's row itself, once, when
it starts. Do this before the first start:

1. Set `NS_AUTH_OIDC_OWNER_SUBJECT` to the subject claim of the person who will administer the
   deployment, exactly as the provider sends it (upper and lower case count).
2. Set `NS_AUTH_OIDC_OWNER_DOMAINS` to the domains you plan to use, for example
   `commercial:acme:catalog:domain:finance`. They need not exist yet. An administrator can only give
   access to domains they manage, and nobody can add a domain to their own row, so a domain that is
   missing here cannot be reached later by the owner alone.
3. Start the API and let the owner sign in. **Admin, Identity, Your access** shows `admin` and
   `domain_steward` with source policy store.
4. If you listed domains, register them now under **Admin, Domains**.

[Identity admin](identity-admin.md#1-the-first-administrator) says what the row holds, when it
expires and how the second person gets one. You need the second person: nobody approves their own
action.

If the owner has left, if the row has expired with no other administrator, or if a domain was
forgotten, name another person as owner and restart. That person must never have had a row. Their row
covers the domains registered at that moment, and they can then change the first owner's row.

## Web application

Serve this `config.json` next to the web application (a mounted file wins over the `NS_UI_*`
variables, which describe Entra only):

    {
      "cloud": "commercial",
      "apiBaseUrl": "/",
      "identity": {
        "kind": "oidc",
        "authority": "https://sso.example.com/realms/neurosphere",
        "clientId": "ns-web",
        "scope": "openid profile",
        "redirectPath": "/"
      }
    }

Register the application at the provider as a public client with the authorization code flow and
PKCE (S256). The redirect URI is the application's origin plus `redirectPath`; the sign-out redirect
is the origin plus `/`. Allow the application's origin for cross-origin requests to the token
endpoint. A mistake in the `identity` block shows the configuration error page.

Tokens stay in the browser's session storage. When the access token is about to expire the
application uses the refresh token, and without one it goes back to the provider.

## Keycloak

Observed on 2026-12-28 with `quay.io/keycloak/keycloak:26.8.2` and the realm in
`infra/compose/portable/keycloak/realm.json`:

| Claim in the access token | Observed |
|---|---|
| `iss` | `<base URL>/realms/<realm>`, no trailing slash. It follows the host name of the request unless the server fixes one |
| `aud` | a string, only when an audience mapper adds it. Absent for a client without that mapper |
| `sub` | a UUID. Absent when the client lacks the default client scope `basic` |
| `azp` | the client id |
| `typ` | `Bearer`. The ID token has `ID` |
| `nbf` | absent |
| `realm_access.roles` | list of realm roles. Absent when the account has none |
| `groups` | list of paths such as `/ns-admins`, only with a group membership mapper |
| `scope` | one string, separated by spaces |

What follows from that:

- Add an audience mapper for the API to every client that calls it, and set
  `NS_AUTH_OIDC_AUDIENCES` to that audience. Do not use the web client's own id: ID tokens carry it.
- Set `NS_AUTH_OIDC_REQUIRED_CLAIMS` to `typ=Bearer` and `NS_AUTH_OIDC_REQUIRE_NBF` to `false`.
- Fix the host name of the server, or tokens requested through another name are refused with
  `wrong_issuer`.
- To tell services from people, add a hardcoded claim mapper to each client, as the realm file does
  with `ns_identity_type`.

Run the checks yourself (Docker needed; the script starts and removes the container):

```bash
uv run python scripts/portable/run_conformance.py --backend keycloak
```

## Amazon Cognito (UNVERIFIED)

Nothing here was observed on a real user pool. The profile assumes that access tokens carry
`client_id` and `token_use=access`, no `aud` and no `nbf`, and that groups arrive in
`cognito:groups`. It therefore uses `client_id` mode, requires `token_use=access` and sets
`NS_AUTH_OIDC_REQUIRE_NBF` to `false`.

In `client_id` mode a token that does carry `aud` is refused, because it names an audience the API
was not told about. If your pool issues such tokens, use `aud` mode.

If the pool's metadata has no end-session endpoint, signing out ends the session in the application
only; the provider may sign the person in again without asking.

## When it does not start or a token is refused

An unsafe or incomplete configuration leaves the `authz` component in state `failed` in `/readyz`,
with one of the reasons below. Protected routes then answer 503 `authz_unconfigured`.

| Reason | Fix |
|---|---|
| `oidc_..._missing` | set the named variable |
| `oidc_owner_subject_invalid` | the owner subject is longer than 128 characters or has characters no token subject may have |
| `oidc_owner_domains_invalid` | list full domain ids of this deployment, and set the owner subject too |
| `oidc_unknown_setting` | a variable starting with `NS_AUTH_OIDC_` is not in the table above, usually a typo. Correct or remove it |
| `oidc_issuer_invalid`, `oidc_jwks_uri_invalid` | a plain URL with a lower-case host, no query |
| `oidc_issuer_not_https`, `oidc_jwks_uri_not_https` | use https |
| `oidc_jwks_origin_mismatch` | the key URL is on another origin: set the allowed origin |
| `oidc_audience_invalid` | remove the wildcard or the stray space |
| `oidc_audience_mode_conflict` | set audiences or client ids, not both |
| `oidc_issuer_is_entra` | use `NS_AUTH_PROVIDER` `entra` |
| `oidc_dev_issuer_outside_local` | the development issuer works only with `NS_ENV` `local` |
| `oidc_government_unsupported` | use Entra in the Government cloud |
| `role_mapping_provider_unsupported` | unset `NS_AUTH_ROLE_MAPPINGS` |

A refused token gets 401 with a reason such as `wrong_issuer`, `wrong_audience`, `wrong_client`,
`wrong_tenant`, `missing_claim`, `claim_mismatch`, `ambiguous_audience`, `token_expired` or
`unknown_kid`. Neither the response nor the log holds the token or a claim value. A valid token of a
person without a role gets 403.

## Turn it off

Set `NS_AUTH_PROVIDER` to `entra` (or remove it), set `NS_AUTH_TENANT_ID` and `NS_AUTH_AUDIENCES`,
and serve the previous `config.json`. Principal ids differ between the two providers, so roles must
be granted again.
