# NeuroSphere registration check (GitHub Action)

A composite Action that asks NeuroSphere, before a workflow ships an agent version, whether the
version is registered, approved, free of open policy violations, risk-assessed and
safety-evaluated. It calls `POST /api/v1/governance/checks/registration` and sets the step's exit
code from the answer. The full guide, including the operator steps for the Entra app
registration and federated credential, is `docs/integrations/cicd.md`.

A pass reports what NeuroSphere had recorded at `decided_at`. It is not an approval, and the
check blocks nothing by itself: the workflow decides what a failed or undecided check stops.

## Exit codes

| Exit | When | Job |
|---|---|---|
| 0 | `result: pass`, or `result: warn` with `exit_code: 0` (a decided warning) | succeeds |
| 1 | `result: fail`: a check listed in `NS_GOV_CHECK_FAIL_ON` failed | fails |
| 2 | `result: warn` with `exit_code: 2` (a required check could not be decided) | fails, unless `fail-on-unknown: false` |
| 2 | no well-formed answer: network error, timeout, redirect, 401, 403, 404, 429, 5xx, an oversized or malformed body, missing `id-token: write` | always fails |

`fail-on-unknown: false` relaxes only an answered exit 2. An error never becomes 0.

## Authentication

No secret. The job needs `permissions: id-token: write`; `check.py` asks the runner for its OIDC
token (audience `api://AzureADTokenExchange`, or `api://AzureADTokenExchangeUSGov` with
`cloud: government`), exchanges it at Entra for an access token to `api-scope`, and calls the
API. The tokens stay in the client's memory: they are never printed, written to an output or
handed to another process. Each statement here comes from `docs/integrations/cicd-verification.md`.

## Inputs

| Input | Required | Default | Meaning |
|---|---|---|---|
| `api-url` | yes | | NeuroSphere API base URL (https) |
| `api-scope` | yes | | the API's application ID URI plus `/.default` |
| `tenant-id` | yes | | Entra tenant |
| `client-id` | yes | | client id of the CI app registration with the federated credential |
| `cloud` | no | `commercial` | `commercial` or `government` |
| `agent-id` / `agent-version-id` | one of them | | canonical ids |
| `semver` | no | | with `agent-id`, selects the version |
| `config-hash` | no | | `sha256:<64 hex>` of the configuration about to ship |
| `config-file` | no | | a file to hash into `config-hash` |
| `environment` | no | `production` | target environment |
| `run-ref` | no | `<repository>/runs/<run id>/<attempt>` | run reference recorded in the audit trail |
| `fail-on-unknown` | no | `true` | `false` lets an answered exit 2 pass |
| `timeout-seconds` | no | `30` | per request; one retry on a connection error only |

## Outputs

`result` (`pass`, `fail`, `warn`, or `error`), `exit-code`, `check-id` (find it in the
NeuroSphere audit trail under `governance.registration_check`) and `reasons`
(`check=status:reason_code` pairs, or the error code).

## Example

`examples/workflow.yml`. The runner needs Python 3.10 or later (`python3` or `python` on the path;
GitHub-hosted runners have it).
