# Verification: CI/CD workload identity federation

This page records what the official GitHub and Microsoft documentation says about how a CI
workflow gets a token for the NeuroSphere API without a stored secret (PRP-129 item 1). Every
statement about tokens in [CI/CD registration check](cicd.md), in the GitHub Action under
`integrations/github-action/` and in the Azure DevOps and Jenkins recipes comes from this page.
Nothing here was tested against a live tenant: the live federation run is OPEN (see the last
section).

## Source URLs and retrieval date

All pages were fetched on 2026-12-20.

| Id | Page | Retrieved |
|---|---|---|
| A | <https://docs.github.com/en/actions/reference/security/oidc> | 2026-12-20 |
| B | <https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-cloud-providers> | 2026-12-20 |
| C | <https://learn.microsoft.com/entra/workload-id/workload-identity-federation-create-trust#configure-a-federated-identity-credential-on-an-app> | 2026-12-20 |
| D | <https://learn.microsoft.com/entra/workload-id/workload-identity-federation-considerations> | 2026-12-20 |
| E | <https://learn.microsoft.com/entra/workload-id/workload-identity-federation-config-app-trust-managed-identity> | 2026-12-20 |
| F | <https://learn.microsoft.com/azure/developer/github/connect-from-azure-openid-connect> | 2026-12-20 |
| G | <https://learn.microsoft.com/entra/identity-platform/v2-oauth2-client-creds-grant-flow#get-a-token> | 2026-12-20 |
| H | <https://learn.microsoft.com/dotnet/api/overview/azure/identity-readme> | 2026-12-20 |
| I | <https://learn.microsoft.com/azure/databricks/dev-tools/auth/oauth-federation-policy> | 2026-12-20 |

## Step 1: the workflow asks GitHub for an OIDC token

Confirmed (A, B):

- The job (or workflow) needs `permissions: id-token: write`. That permission only allows
  fetching the OIDC token; it gives no write access to other resources (A).
- Without a third-party action, the runner exposes two environment variables,
  `ACTIONS_ID_TOKEN_REQUEST_URL` and `ACTIONS_ID_TOKEN_REQUEST_TOKEN`. The workflow calls the URL
  with `Authorization: Bearer` plus the request token and adds an `audience` query parameter. The
  page's example appends `&audience=api://AzureADTokenExchange`: the URL already carries a query
  string, so the parameter is joined with `&` (A).
- The curl example in B sends `Accept: application/json; api-version=2.0` and reads the token
  from the JSON field `value` (B).
- The toolkit alternative is `core.getIDToken()`; the page states no default audience (B).
- The issuer for GitHub.com is `https://token.actions.githubusercontent.com` (A).

Not confirmed: the token lifetime. The GitHub pages say only that `exp` is the expiry.

## Step 2: the subject claim the federated credential must match

Confirmed (A):

| Workflow context | `sub` format |
|---|---|
| Job with an environment | `repo:ORG-NAME/REPO-NAME:environment:ENVIRONMENT-NAME` |
| Pull request (job names no environment) | `repo:ORG-NAME/REPO-NAME:pull_request` |
| Branch (no environment, not a pull request) | `repo:ORG-NAME/REPO-NAME:ref:refs/heads/BRANCH-NAME` |

Immutable subjects: `repo:OWNER@OWNER-ID/REPO@REPO-ID:ref:refs/heads/BRANCH` is the default for
repositories created after July 15, 2026. Source A shows this form for branch refs only; the
form for environment and pull-request subjects is not confirmed (see Not confirmed). Repositories renamed or transferred after that date also move to
it; older repositories keep the old format unless they opt in. GitHub Enterprise Server does not
offer it. The token also carries the claims `repository_id` and `repository_owner_id` (A).

Practical consequence: the operator reads the subject format the repository actually uses
before creating the federated credential. A subject that does not match is accepted when the
credential is created and only fails at token exchange (D).

## Step 3: the federated identity credential on the Entra app registration

Confirmed (C, D):

- On the app registration that represents the CI caller: `issuer`
  `https://token.actions.githubusercontent.com`, `subject` as in step 2, and `audiences`
  `["api://AzureADTokenExchange"]` (the recommended value; the audience is mandatory) (C).
- Created with Microsoft Graph `POST https://graph.microsoft.com/applications/{object-id}/federatedIdentityCredentials`
  or with `az ad app federated-credential create --id <APPLICATION-OBJECT-ID> --parameters credential.json` (C).
- Issuer and subject must match the external token's `iss` and `sub` exactly. Exactly one
  audience per credential, at most 20 federated credentials per app, no wildcards in any
  property (D).
- Right after creation a token request can fail with `AADSTS70021: No matching federated
  identity record found for presented assertion.` while the credential propagates; wait and
  retry (D).
- Anyone who can add a secret or certificate to the app can add a federated credential. When
  "Users can register applications" is No, an Application Administrator or the application
  owner must do it (D).

## Step 4: exchange the GitHub token for an Entra access token

Confirmed (G): the "access token request with a federated credential" case of the client
credentials flow. POST to `https://<authority>/<tenant-id>/oauth2/v2.0/token` with the form
fields:

| Field | Value |
|---|---|
| `client_id` | the application (client) id of the CI app registration |
| `scope` | `<application ID URI of the NeuroSphere API>/.default` (one resource only) |
| `client_assertion_type` | `urn:ietf:params:oauth:client-assertion-type:jwt-bearer` |
| `client_assertion` | the GitHub OIDC token from step 1 |
| `grant_type` | `client_credentials` |

The response JSON carries `token_type` (`Bearer`), `expires_in` and `access_token`. The workflow
then calls the NeuroSphere API with that access token. No `az` CLI and no `azure/login` step is
needed for this: the stdlib client in `integrations/github-action/check.py` does the two HTTP
calls itself.

The `azure/login` action (F) is the documented alternative for workflows that also run Azure
CLI steps. Its `audience` input defaults to `api://AzureADTokenExchange`, "available for public
clouds"; for non-public clouds the page says to set the appropriate value.

## Cloud availability

| | Commercial | US Government |
|---|---|---|
| Token audience | `api://AzureADTokenExchange` (C, E, F) | `api://AzureADTokenExchangeUSGov` (E) |
| Authority host | `https://login.microsoftonline.com` (G, H: public cloud default) | `https://login.microsoftonline.us` (H) |
| `azure/login` | `environment: AzureCloud` (default) (F) | `environment: AzureUSGovernment` (F) |
| Status | CONFIRMED from documentation | CONFIRMED from Learn text only |

The Government audience appears on page E, the managed-identity-as-credential page; it is the
only page found that names it. No GitHub-specific walkthrough for US Government was found, so the
Government flow is confirmed from Microsoft Learn text, not from an end-to-end guide. China
(21Vianet) uses `api://AzureADTokenExchangeChina` (E); NeuroSphere does not target that cloud.

## Azure DevOps and Jenkins

Not confirmed for an Entra app registration. Page I (an Azure Databricks page) describes an
Azure DevOps workload identity service connection with issuer
`https://vstoken.dev.azure.com/<org-id>`, audience `api://AzureADTokenExchange` and subject
`sc://<org>/<project>/<connection>`. That page is about a Databricks federation policy, not an
Entra federated credential, so it is not used here. No Jenkins page was read.

Consequence: NeuroSphere ships no Azure DevOps or Jenkins integration, only `curl` recipes. Those
recipes read an access token, or the client secret of a CI app registration, from the
platform's own secret store (Azure DevOps secret variables or a variable group, the Jenkins
credentials store) and say so plainly. The GitHub Action never falls back to a client secret.

## What NeuroSphere itself decides

These come from this repository, not from the pages above:

- The NeuroSphere API's application ID URI (the `scope` prefix in step 4) is the deployment's
  own value, set by the operator who registered the API.
- The CI principal needs the `registration.check` permission on the domains it checks. It holds
  it through one of the read-class roles (viewer is the smallest); see
  [CI/CD registration check](cicd.md).

## Open items

- OPEN: one workflow run in a real repository against a deployed NeuroSphere environment, with a
  real app registration, federated credential and role assignment. It needs an operator and
  `NS_LIVE_APPROVED=1`, and was not run (handed to PRP-136).
- OPEN: the US Government flow end to end (audience `api://AzureADTokenExchangeUSGov`,
  authority `login.microsoftonline.us`).
- Not confirmed: GitHub OIDC token lifetime; Azure DevOps federation for Entra apps; the
  immutable subject form for environment and pull-request jobs (source A shows it for branch
  refs only). Read the `sub` claim from a token the repository actually issues before creating
  the federated credential.
