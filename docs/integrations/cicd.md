# CI/CD registration check

A deployment pipeline can ask NeuroSphere, before it ships an agent version, whether that version
is registered, approved, free of open policy violations, risk-assessed and safety-evaluated. The
answer carries one status and reason code per check, a result and a fixed exit code the pipeline
can act on.

What a pass means: NeuroSphere had those records at `decided_at`. A pass is not an approval and
does not make a release safe or acceptable to anyone. The check blocks nothing by itself; the
pipeline decides what a failed or undecided answer stops. It also never approves, activates,
suspends or waives anything: approvals stay with the action executor and its reviewers.

GitHub Actions is the first-class integration (a composite Action in
`integrations/github-action/`). Azure DevOps and Jenkins get the `curl` recipes below and nothing
more. Token statements on this page come from [the verification record](cicd-verification.md).

## API

`POST /api/v1/governance/checks/registration`, body `RegistrationCheckRequest` (`policy/v1`,
at most 4096 bytes, unknown properties refused), answer `RegistrationCheckResponse` with
`Cache-Control: no-store`.

```json
{
  "schema_version": "1.0.0",
  "agent_id": null,
  "agent_version_id": "commercial:contoso:foundry:agent_version:support-bot/v3",
  "semver": null,
  "config_hash": "sha256:<64 hex>",
  "environment": "production",
  "pipeline": {"provider": "github_actions", "run_ref": "contoso/support-bot/runs/1042/1"}
}
```

Name the version with `agent_version_id`, or name the agent with `agent_id` plus `semver` (or
`config_hash`) and NeuroSphere picks the one matching version; two versions with the same
`semver` answer `ambiguous_version`. The body carries no cloud, customer or domain: they come
from the caller's token.

## Exit codes

| Result | `exit_code` | Meaning |
|---|---|---|
| `pass` | 0 | every check passed or does not apply |
| `warn` | 0 | decided; a check outside `NS_GOV_CHECK_FAIL_ON` did not pass |
| `fail` | 1 | a check in `NS_GOV_CHECK_FAIL_ON` failed |
| `warn` | 2 | could not decide: a check in `NS_GOV_CHECK_FAIL_ON` is `unknown` |

A client treats every other outcome as exit 2: a network error, a timeout, a redirect, HTTP 401,
403, 404, 429 or 5xx, and an answer that is too large or does not parse. Exit 2 fails the job
unless the pipeline sets `fail-on-unknown: false`, which relaxes only an answered exit 2.

## Checks

| Check | Passes when | Reason codes |
|---|---|---|
| `registered` | the version exists in a domain you may check, is not deprecated or retired, and its `config_hash` (and `semver`) equal the ones sent | `registered`, `not_registered`, `version_not_found`, `version_deprecated`, `version_retired`, `agent_deprecated`, `agent_retired`, `config_hash_mismatch`, `semver_mismatch`, `ambiguous_version`, `lookup_truncated`, `catalog_unavailable` |
| `approved` | the version's approval record is `approved`; `pending`, `rejected` and `suspended` fail; `not_applicable` when no published registration rule requires approval | `approved`, `approval_pending`, `approval_rejected`, `approval_suspended`, `approval_required`, `approval_not_required`, `approval_rule_unavailable`, `policy_plane_unavailable`, `version_not_specified` |
| `policy_clean` | no open policy violation at or above `NS_GOV_CHECK_MIN_SEVERITY` on the version or its agent (an excepted violation does not count) | `no_open_violations`, `open_violations`, `violations_truncated`, `policy_plane_unavailable` |
| `risk_assessed` | the agent is in a registered AI system with a recorded risk determination and, where that tier is listed in `NS_RISK_ASSESSMENT_REQUIRED_TIERS`, an approved impact assessment | `risk_recorded`, `no_ai_system`, `no_risk_determination`, `assessment_not_approved`, `risk_register_unavailable` |
| `safety_evaluated` | reports `unknown` until safety evaluation records ship (PRP-131) | `safety_records_unavailable`, later `safety_evaluated`, `no_safety_evaluation` |

Every check can also answer `check_error` (`unknown`), and every check but `registered` answers
`not_registered` (`not_applicable`) when the version was not found. The answer never names an
entity, a violation, a tier or a system; `evidence_ref` is the version id only when the caller
also holds `data.read` in its domain.

No existence oracle: an id that does not exist, one in another domain, customer or cloud, and one
in a domain where the caller lacks `registration.check` all get the same answer:
`registered: fail` / `not_registered`, everything else `not_applicable`.

## Permission and role

The route needs `registration.check`. There is no CI role (owner decision GD-45): the read-class
roles hold it, viewer, analyst, domain steward and admin. Give the CI principal viewer on the
domains it ships to. Be aware that viewer also grants `data.read`, `grant.read`,
`govpolicy.read` and `risk.read` on those domains, so the CI principal can read catalog data
there through the other APIs. If that is too much, the owner can ask for a dedicated `ci` role in
a later contracts change.

`registration.check` itself writes nothing. Callers without it (no role, another cloud, an
expired assignment, a security auditor) get 403 and a denial record.

## Operator steps: federated credential (GitHub Actions)

These are done once per repository by an operator; NeuroSphere does not do them.

1. Register an Entra application for the CI caller (or reuse one). Note its application
   (client) id and object id.
2. Read the OIDC subject the repository will present. A job with `environment: production` uses
   `repo:<org>/<repo>:environment:production`. Repositories created, renamed or transferred
   after July 15, 2026 use an immutable form; GitHub documents it for branch refs as
   `repo:<owner>@<owner-id>/<repo>@<repo-id>:ref:refs/heads/<branch>`, and its form for
   environment and pull-request jobs is not confirmed (see the verification record). Read the
   `sub` claim from a token the repository actually issues and use it exactly: a wrong subject
   is accepted when the credential is created and only fails at the token exchange.
3. Add a federated identity credential with issuer `https://token.actions.githubusercontent.com`,
   that subject, and audience `api://AzureADTokenExchange` (US Government:
   `api://AzureADTokenExchangeUSGov`):
   `az ad app federated-credential create --id <application-object-id> --parameters credential.json`.
   A wrong subject is accepted here and only fails at token exchange.
4. Give the CI app's service principal the viewer role on the domains it checks, in the
   NeuroSphere identity administration (Admin, Identity, role assignments).
5. Copy `integrations/github-action/examples/workflow.yml` into the repository and fill in
   `api-url`, `api-scope` (`<NeuroSphere API application ID URI>/.default`), `tenant-id`,
   `client-id` and the agent ids. The workflow needs `permissions: id-token: write` and names no
   secret.
6. Right after step 3 the first run can fail with `AADSTS70021` while the credential propagates;
   the Action retries it a few times.

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `NS_GOV_CHECK_ENABLED` | `true` | `false` removes the route (404); a pipeline then exits 2 |
| `NS_GOV_CHECK_FAIL_ON` | `registered,approved,policy_clean` | checks whose `fail` fails the answer and whose `unknown` makes it undecided |
| `NS_GOV_CHECK_MIN_SEVERITY` | `high` | lowest open-violation severity that fails `policy_clean` |
| `NS_GOV_CHECK_RATE_PER_MINUTE` | `60` | refill per principal per API replica |
| `NS_GOV_CHECK_BURST` | `20` | bucket size per principal per API replica |
| `NS_RISK_ASSESSMENT_REQUIRED_TIERS` | empty | recorded tier tokens that need an approved assessment (the customer decides, GD-36) |

The component is `governance_checks` in the readiness checklist
([system settings](../runbooks/system-settings.md)).

## Limits and audit

- Rate limit per principal, in memory per API replica: the effective limit is the number of
  replicas times the setting. Over it the answer is 429 `rate_limited` with `Retry-After`, before
  anything is read, and a denied audit record.
- Every call writes one `governance.registration_check` audit record: the check id, the run
  reference, the result, the exit code and the reason codes. Never a token, a name or the body.
  Check results are not stored for later retrieval.

## Azure DevOps recipe

No extension. Federation for an Entra app from Azure DevOps is not confirmed (see the
verification record), so this recipe reads a credential from the pipeline's secret store: a
secret variable or variable group mapped into the step's environment. Map either an access token
(`NS_ACCESS_TOKEN`) or the CI app's client secret (`NS_CLIENT_SECRET`); never echo either.

```bash
set -euo pipefail
if [ -z "${NS_ACCESS_TOKEN:-}" ]; then
  NS_ACCESS_TOKEN="$(curl -sS --max-time 30 -X POST "https://login.microsoftonline.com/${NS_TENANT_ID}/oauth2/v2.0/token" --data-urlencode "client_id=${NS_CLIENT_ID}" --data-urlencode "client_secret=${NS_CLIENT_SECRET}" --data-urlencode "scope=${NS_API_SCOPE}" --data-urlencode "grant_type=client_credentials" | jq -r '.access_token // empty')" || exit 2
fi
[ -n "$NS_ACCESS_TOKEN" ] || exit 2
BODY="$(jq -cn --arg v "$NS_AGENT_VERSION_ID" --arg h "$NS_CONFIG_HASH" --arg r "$BUILD_REPOSITORY_NAME/runs/$BUILD_BUILDID" '{schema_version:"1.0.0", agent_id:null, agent_version_id:$v, semver:null, config_hash:$h, environment:"production", pipeline:{provider:"azure_devops", run_ref:$r}}')"
STATUS="$(curl -sS --max-time 30 --max-redirs 0 -o answer.json -w '%{http_code}' -X POST "${NS_API_URL}/api/v1/governance/checks/registration" -H "Authorization: Bearer ${NS_ACCESS_TOKEN}" -H 'Content-Type: application/json' --data "$BODY")" || exit 2
[ "$STATUS" = "200" ] || exit 2
CODE="$(jq -r '.exit_code' answer.json)" || exit 2
jq -r '.checks[] | "\(.check)=\(.status):\(.reason_code)"' answer.json
case "$CODE" in
  0|1) exit "$CODE" ;;
  2) [ "${NS_FAIL_ON_UNKNOWN:-true}" = "false" ] && exit 0 || exit 2 ;;
  *) exit 2 ;;
esac
```

For US Government use `https://login.microsoftonline.us`. Set `run_ref` to letters, digits and
`. _ / -` only.

## Jenkins recipe

Same script in a `sh` step, with `provider:"jenkins"` and `run_ref` built from `JOB_NAME` and
`BUILD_NUMBER` (replace spaces). Bind the credential from the Jenkins credentials store:

```groovy
withCredentials([string(credentialsId: 'neurosphere-ci-token', variable: 'NS_ACCESS_TOKEN')]) {
  sh './ci/neurosphere-check.sh'
}
```

The build step's exit status is the gate: 0 continue, 1 or 2 stop (2 continues only with
`NS_FAIL_ON_UNKNOWN=false`).

## Rollback

`NS_GOV_CHECK_ENABLED=false` and an API restart remove the route; pipelines that call it get 404
and exit 2. Nothing but audit records is stored.

## Open items

- OPEN: a live run in a real repository against a deployed environment (app registration,
  federated credential, role assignment, one workflow run). Needs an operator and
  `NS_LIVE_APPROVED=1`.
- OPEN: the US Government flow end to end.
- The safety check reports `unknown` until safety evaluation records ship.
