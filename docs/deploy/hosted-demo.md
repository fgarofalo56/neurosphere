# Hosted demo runbook (PRP-32)

Status: the offline pieces (Bicep, deploy script, seeder, smoke) are built and unit-tested. No live
step has run. Every step S1-S10 below is **OPEN** until the operator runs it and the evidence lands
in `docs/evidence/PRP-32/`. Nothing here is an availability, compliance or authorization claim.

This runbook stands up one persistent, right-sized demo in the Limitlessdata tenant, subscription
`Limitlessdata - DMLZ`, region `centralus`, resource group `rg-neurosphere-demo`. Azure Commercial
only. The repo is public, so every id below is a placeholder. You pass real values as arguments
and never commit them.

To make a hosted environment show the tenant it runs in (real sources on, synthetic data removed),
use `docs/deploy/hosted-real-tenant.md` instead of the seed step below.

## 1. Architecture

The frontend is the only public site. It serves the SPA over HTTPS (Entra sign-in in the browser)
and proxies same-origin `/api/` calls to the API site. The API site has no public path: its own
hostname is reached only through a private endpoint in the hub. The workers site has no inbound
path. All three sites join the hub subnet `snet-functions` through regional VNet integration with
route-all on. Cosmos DB (serverless), Event Hubs (Standard), Storage and Key Vault are private
only, each with a private endpoint in the hub `snet-private-endpoints` and an A record in the
existing hub private DNS zone. Nothing creates a VNet, subnet, peering or DNS zone.

The workers run six roles (ingestion, projections, aggregates, actions, hitl_timers, lifecycle).
Recommendations and evaluations are not run hosted; the seeder writes them. There is no AI
Search and no APIM. The copilot uses a deployment on the shared Foundry account through the API's
managed identity, with no keys.

```mermaid
flowchart LR
  user[Operator / evaluator browser] -->|HTTPS, Entra sign-in| web[App Service: web]
  web -->|same-origin /api via VNet| apipe[(API private endpoint)]
  apipe --> api[App Service: api, public access off]
  workers[App Service: workers, no inbound] --> eh
  api --> cosmos[(Cosmos DB serverless)]
  api --> kv[(Key Vault)]
  api -->|Cognitive Services OpenAI User| foundry[Shared Foundry account]
  workers --> cosmos
  workers --> eh[(Event Hubs Standard)]
  workers --> blob[(Blob: checkpoints, archive)]
  subgraph hub[Existing hub VNet - shared, not created here]
    web
    api
    workers
    apipe
    cosmos
    eh
    blob
    kv
  end
  op[Operator workstation on P2S VPN] -->|seed, Entra identity| cosmos
```

The diagram is Mermaid source only. `scripts/render_mermaid.py` renders just the five blocks of
`docs/ARCHITECTURE.md`, so no SVG was produced for this runbook.

## 2. Prerequisites

Operator access:

- Roles on `Limitlessdata - DMLZ`: Owner, or Contributor plus User Access Administrator on
  `rg-neurosphere-demo` (role assignments are created). Network Contributor-level join rights on the
  hub subnet and private endpoint and DNS-zone-group rights on the hub zones. Cognitive Services
  Contributor-level rights to assign a role on the shared Foundry account.
- Entra: rights to edit the app registration used for sign-in and to assign users to its app roles
  (Application Administrator or owner of the app).
- Tools: `az` (signed in), `uv`, Git Bash. Run scripts with `uv run python`, never plain `python`.

Account selection. The script checks `az cloud show` is `AzureCloud` and that the active account
equals `--subscription`. It never runs `az account set`. You do:

```
az account set --subscription "Limitlessdata - DMLZ"
```

and when you finish, restore your default subscription (for example `Limitlessdata - Main`):

```
az account set --subscription "<your-default-subscription-name>"
```

P2S VPN. Cosmos is private (a management-group Modify policy forces `publicNetworkAccess` off), so
the seed step and the one-time secret creation need the point-to-site VPN. The generated VPN profile
must carry the resolver `10.0.9.4` as its DNS server plus these name suffixes:

- `.documents.azure.com`
- `.servicebus.windows.net`
- `.blob.core.windows.net`
- `.vault.azure.net`

Verify resolution with `Resolve-DnsName` from a `.ps1` file, not `nslookup` (nslookup ignores the
name resolution policy table the VPN client writes). Put this in `temp/check-dns.ps1`:

```powershell
param([string[]]$Names)
foreach ($n in $Names) { Resolve-DnsName -Name $n -Type A | Select-Object Name, IPAddress }
```

then run it with `powershell -NoProfile -ExecutionPolicy Bypass -File temp/check-dns.ps1 -Names <cosmos-account>.documents.azure.com`.
A private address in the hub range means the VPN path works. A public address, or no answer, means
the profile is missing the DNS server or the suffix.

Common rules for every command below:

- `NS_LIVE_APPROVED=1` must be set for the command, otherwise the script exits 2 and runs no `az`.
- Prefix `MSYS_NO_PATHCONV=1` on any command with a `/subscriptions/...` argument, or Git Bash
  rewrites it into a Windows path.
- Redirect long runs to a log and read the exit code with `echo $?`. A pipe into `tail` hides it.
- Exit codes: 0 ok, 1 failed (evidence written), 2 refused (nothing changed), 4 partial
  (`teardown` only: the resource group was left because a platform-managed child is still live;
  re-run `teardown` later, see section 7).
- Pass `--operator <your-handle>` on every mutating command. It is a name or handle, not an email.
- Agents cannot run `az deployment`. Deploys run only through this script, started by you.

The infra flags are the same for `preflight`, `plan`, `deploy` and `status`. Set them once as shell
variables in your session (do not write them to a tracked file):

```
SUB=<subscription-id>
HUB_ARGS="--integration-subnet-id <hub-snet-functions-id> --private-endpoint-subnet-id <hub-snet-private-endpoints-id> --cosmos-zone-id <cosmos-zone-id> --eventhubs-zone-id <eventhubs-zone-id> --blob-zone-id <blob-zone-id> --webapps-zone-id <webapps-zone-id> --keyvault-zone-id <keyvault-zone-id>"
```

The commands below spell the flags out for clarity. In practice substitute `$HUB_ARGS`.

## 3. Steps S1-S10

Each live step needs `NS_LIVE_APPROVED=1` and your explicit approval for that step, recorded in
the evidence (operator, UTC time, step, token). A step that did not run stays **OPEN**.

### S1 Preflight (read-only)

Checks cloud, account, providers, that `snet-functions` is empty, delegated and has internet
egress (no route table, no outbound Internet deny), that the hub zones exist, and that the Foundry
deployment is present.

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py preflight \
  --subscription <subscription-id> \
  --operator <handle> \
  --integration-subnet-id <hub-snet-functions-id> \
  --private-endpoint-subnet-id <hub-snet-private-endpoints-id> \
  --cosmos-zone-id <cosmos-zone-id> \
  --eventhubs-zone-id <eventhubs-zone-id> \
  --blob-zone-id <blob-zone-id> \
  --webapps-zone-id <webapps-zone-id> \
  --keyvault-zone-id <keyvault-zone-id> \
  --foundry-account-id <foundry-account-id> \
  --copilot-endpoint <foundry-endpoint-url> \
  --entra-tenant-id <tenant-id> \
  --entra-client-id <api-app-client-id> \
  --image-tag 0.1.0-rc.2 \
  --budget-contact-emails <alert-email> \
  --tag-owner <owner-handle>
```

Evidence: `<date>-preflight`.

### S2 Plan

Creates `rg-neurosphere-demo` (tagged) if it is absent, runs what-if and prints the sha256 of the
normalized change list. Approval: the resource group creation (you are choosing to run it).

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py plan \
  --subscription <subscription-id> \
  --operator <handle> \
  --data-mode demo \
  --integration-subnet-id <hub-snet-functions-id> \
  --private-endpoint-subnet-id <hub-snet-private-endpoints-id> \
  --cosmos-zone-id <cosmos-zone-id> \
  --eventhubs-zone-id <eventhubs-zone-id> \
  --blob-zone-id <blob-zone-id> \
  --webapps-zone-id <webapps-zone-id> \
  --keyvault-zone-id <keyvault-zone-id> \
  --foundry-account-id <foundry-account-id> \
  --copilot-endpoint <foundry-endpoint-url> \
  --entra-tenant-id <tenant-id> \
  --entra-client-id <api-app-client-id> \
  --image-tag 0.1.0-rc.2 \
  --budget-contact-emails <alert-email> \
  --tag-owner <owner-handle>
```

Read the change list. Copy the printed hash for S3. The hash binds the shared resource ids, so a
different id at deploy time changes it. Evidence: `<date>-plan`.

Budget start date (PRP-67). `--budget-start-date` must be the first of a month at midnight UTC,
`yyyy-MM-01T00:00:00Z`; Azure rejects any other value. The bare form `yyyy-MM-01` (what the deploy
workflow passes) is completed to `T00:00:00Z`; anything else, such as the 15th, another hour or a
time zone offset, makes `plan` and `deploy` refuse with exit 2 before any `az` call, so nothing
changes. Without the flag the default is the first of the current month in that format. A budget
already deployed in an earlier month needs that month passed again on a redeploy (see the
real-tenant runbook).
Live proof of a redeploy with the validated value: OPEN (PRP-66).

### S3 Deploy

Creates billable resources and touches shared hub resources. Approval needs the plan hash plus a
token for each shared touch:

- `hub-subnet`: the sites join `snet-functions`.
- `hub-pe`: five private-endpoint NICs in `snet-private-endpoints` (Cosmos, Event Hubs, blob, the
  API site, Key Vault).
- `hub-dns`: A records in the hub `privatelink.*` zones.
- `budget`: the resource-group budget.

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py deploy \
  --subscription <subscription-id> \
  --operator <handle> \
  --data-mode demo \
  --integration-subnet-id <hub-snet-functions-id> \
  --private-endpoint-subnet-id <hub-snet-private-endpoints-id> \
  --cosmos-zone-id <cosmos-zone-id> \
  --eventhubs-zone-id <eventhubs-zone-id> \
  --blob-zone-id <blob-zone-id> \
  --webapps-zone-id <webapps-zone-id> \
  --keyvault-zone-id <keyvault-zone-id> \
  --foundry-account-id <foundry-account-id> \
  --copilot-endpoint <foundry-endpoint-url> \
  --entra-tenant-id <tenant-id> \
  --entra-client-id <api-app-client-id> \
  --image-tag 0.1.0-rc.2 \
  --budget-contact-emails <alert-email> \
  --tag-owner <owner-handle> \
  --approve-plan <plan-sha256> \
  --approve-shared hub-subnet,hub-pe,hub-dns,budget \
  --keep
```

When this run creates the pseudonym secret, the sites already started and App Service has cached
`SecretNotFound` for the Key Vault references (it refetches only every 24 hours, and a plain
restart does not clear it). `deploy` therefore POSTs
`<site id>/config/configreferences/appsettings/refresh` for the API and workers sites, restarts
them, and re-reads the references. A reference that is not `Resolved` fails the step and names the
setting and its status, never a value. If the secret already existed, no refresh is sent.

`--keep` is the default and is accepted for clarity. The script re-runs what-if and refuses before
any create if the hash changed. After it deploys it writes the ownership register to the hosted
Cosmos `deploy_register` container and to `temp/hosted-demo/register-<id>.json`, writes
`temp/hosted-demo/registration.json` (gitignored; the seeder reads it), and re-reads each site's
`publicNetworkAccess` and image. A mismatch fails the run loudly (see Troubleshooting).
Evidence: `<date>-deploy`.

#### Recovering from a failed deploy

If the top-level deployment fails after the nested modules created everything (the 2026-10-27
`ResourceNotFound` on the Cosmos account and Event Hubs namespace outputs), the script stopped
before it wrote the ownership register. A plain re-run would then record every resource as
pre-existing and not ours, and teardown would refuse. Recover with the failed run's evidence:

1. Keep the failed `<date>-deploy.json` and the `<date>-plan.json` it was approved against in
   `docs/evidence/PRP-32/` (or pass `--evidence-dir`). Fix the cause first.
2. Run `plan` again. The resources now exist, so what-if reports mostly NoChange and prints a new
   hash.
3. Run the S3 `deploy` command above with the new `--approve-plan` hash and the same
   `--approve-shared` tokens, plus `--resume-failed docs/evidence/PRP-32/<date>-deploy.json`.

The script refuses (exit 2, before any create) unless the group is ours; the file is a FAIL
`deploy` for this deployment id, resource group and subscription with a `plan-hash` approval; a
plan evidence file with the same `plan_sha256` and a change list is in the evidence directory; and
the local register has no NeuroSphere-created rows. It then registers as ours only the live
resources and budget whose scrubbed id was a Create in that plan, plus private-endpoint NICs named
after a Create'd private endpoint. Anything else stays not ours. The new deploy evidence records
`resumed_from` and `resume_registered_count`. Without the flag nothing changes.

#### One-time pseudonym secret (D4)

Under `NS_ENV=prod` the API refuses to start without a pseudonym key. `deploy` creates the Key
Vault secret once, only when it is absent. It generates the value locally, writes it to a temp file,
passes the file to `az keyvault secret set --file`, and deletes the file. The value is never on a
command line, in output or in evidence. Key Vault is private, so you must be on the P2S VPN for
this step. The script never regenerates the secret: a new key would orphan every policy grant
already made under the old pseudonyms. If the secret exists, the run reports "already present;
left untouched". Never delete and recreate it unless you also intend to re-issue every grant.

### S4 Grant model access

Assigns Cognitive Services OpenAI User on the shared Foundry account to the API's managed identity
(no keys; the account is Entra-only). This changes a shared resource. Approval: `foundry-role`.

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py grant-model-access \
  --subscription <subscription-id> \
  --operator <handle> \
  --foundry-account-id <foundry-account-id> \
  --approve-shared foundry-role
```

Evidence: `<date>-grant-model-access`. Without S4 the copilot stays disabled with a reason. That is
acceptable and is reported, not hidden. Even with S4 it remains disabled until a dated Commercial
`centralus` capability row exists for the chosen model (decision 5). On the shipped matrix the Commercial
Foundry base row is `available` (2026-11-10) but there is no per-model Commercial row.

### S5 Entra redirect and user assignment

Adds the hosted SPA redirect URI to the existing API app registration. The script does a Graph GET,
merges, then PATCHes from a body file, because a PATCH of `spa.redirectUris` replaces the whole
array. It records the prior list and, at teardown, removes only the URI it added. This is a tenant
change. Approval: `entra-app`.

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py entra-redirect \
  --subscription <subscription-id> \
  --operator <handle> \
  --entra-client-id <api-app-client-id> \
  --approve-shared entra-app
```

Evidence: `<date>-entra-redirect`.

Users and app roles are assigned by you in Entra, not by the script. The app roles already exist on
the registration (PRP-29): `viewer`, `analyst`, `domain_steward`, `admin`, `security_auditor`. In the
Entra admin center open Enterprise applications, find the API app, then Users and groups, Add
user/group, pick the user and one role. A user with no role can sign in but sees nothing. To test
the hidden-route check, also keep one user on `viewer` only. Policy grants to domains come from the
seeder (S7) for the operator's object id; other users need their own grants through the product.

### S6 Seed access (grant)

Gives the operator identity time-boxed data-plane roles on NeuroSphere-owned resources only:
Cosmos Data Contributor (database scope), Event Hubs Data Sender (hub scope), Storage Blob Data
Contributor (archive container) and Key Vault Secrets User (the pseudonym secret). Be on the P2S
VPN. The script refuses if the register does not show those resources as created by NeuroSphere.

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py seed-access \
  --subscription <subscription-id> \
  --operator <handle> \
  --grant \
  --principal <operator-object-id> \
  --expires-hours 8
```

`--expires-hours` is a hint written to the evidence. Nothing expires the grant for you, so revoke it
in S7. Evidence: `<date>-seed-access`.

### S7 Seed, then revoke

Demo environments only. Synthetic data only. The seeder refuses a registration whose data mode is
`real-tenant` and any run without `--demo-environment <deployment-id>` matching the registered
deployment. The seeder verifies the registration, runs every endpoint through the hosted
guard (it allows exactly the registered hosts, only with `NS_LIVE_APPROVED=1` and a matching
deployment id, and refuses any key or connection string), generates the deterministic synthetic
world, then writes it with Entra auth. It creates no database or container; Bicep owns those.

```
NS_LIVE_APPROVED=1 NS_ENV=prod NS_SANDBOX_HOSTED_DEPLOYMENT_ID=<deployment-id> NS_AUTH_TENANT_ID=<tenant-id> \
  uv run python scripts/gates/hosted_demo_seed.py \
  --operator-object-id <operator-object-id> \
  --demo-environment <deployment-id> \
  --registration temp/hosted-demo/registration.json \
  --profile small
```

`--profile demo` seeds a larger world. Evidence holds counts only: `hosted_demo_seed.json`
(renamed to `<date>-seed` when you commit it). Then revoke the roles:

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py seed-access \
  --subscription <subscription-id> \
  --operator <handle> \
  --revoke \
  --principal <operator-object-id>
```

Revoke is register-bound: it deletes only assignments that exist live and that the register
records as created by `seed-access` (the S6 grant), drops those register rows, and logs the count
actually removed (`removed 0 (none registered)` when there is nothing to remove). A matching
assignment that someone else created is left in place. S6 and S7 pass the full role-definition id
(`/subscriptions/<id>/providers/Microsoft.Authorization/roleDefinitions/<guid>`) to `--role`,
because a bare GUID failed to resolve at the blob-container scope.

### S8 Release tag

The images pulled by the sites come from the public GHCR packages
`ghcr.io/fgarofalo56/neurosphere/{api,workers,frontend}`. Tag `v0.1.0-rc.2` is cut with
`docs/release/release-process.md` and verified with `docs/release/verify.md` (cosign signatures and
SBOM attestations). Pushing the tag publishes public images, so it needs your explicit approval.
Record each image digest in `docs/evidence/PRP-32/release-v0.1.0-rc.2.md`. This step must happen
before S3 for a first deploy, since S3 pins that tag.

### S9 Smoke

Automated, unauthenticated checks. They write evidence.

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py smoke \
  --subscription <subscription-id> \
  --operator <handle>
```

What it checks: the frontend `/` is 200; `/config.json` is 200 with `no-store`, the expected keys,
non-zero ids and `apiBaseUrl` equal to `/`; an unauthenticated `GET /api/v1/me/domains` through the
frontend is 401 (the proxy reaches the API and auth is enforced); the API's own public hostname is
refused; all three sites are `Running`; the `HealthCheckStatus` metric is healthy. The metric is read
at the 5-minute grain (`PT5M`) over the last hour, because Azure Monitor does not offer a finer grain
for it. If `az monitor metrics list` itself fails, the check reports the first line of the az error
(scrubbed) rather than "no datapoints". Evidence: `<date>-smoke`.

PRP-67 tightened the smoke. Every item below is OPEN until PRP-66 runs it against the live
environment; offline tests cover each one.

- `readyz-not-proxied` asserts exactly 404 on both `/readyz` and `/readyz/`. The old rule (anything
  but 200) let a 301, 500 or a changed edge pass, and nginx answers 200 on `/readyz/` through the
  SPA fallback, which must now fail the check.
- `HealthCheckStatus` is read up to 3 times, waiting 20 s and then 40 s between reads, for a fresh
  deploy that has no or low datapoints yet. It fails after the third read, so the wait is bounded at
  about one minute per site. The same bounds apply to a failed `az monitor metrics list`.
- `ingest-unauthenticated-401` sends an unauthenticated `POST /api/v1/ingest/otlp/traces` through
  the frontend and expects 401. A 503 fails the check and its message says the ingest edge needs the
  producer store (PRP-41): an edge without it answers 503 to everything, so 401 proves the store is
  wired and credentials are enforced.
- The az error line in the smoke output is scrubbed by allowlist. URLs, resource ids and GUIDs go
  first, then every word that is not a common English word or a known Azure error code (for example
  `AuthorizationFailed`) is replaced with `<redacted>`, so no resource-group, site or tenant name
  survives. Add a word to `SAFE_ERROR_WORDS` in `scripts/gates/_hosted_demo_smoke.py` only if it can
  never be a customer-chosen name.

Then the manual browser run, which needs your sign-in:

1. Open `https://<prefix>-web.azurewebsites.net` in a Playwright-controlled browser, sign in, and
   save the storage state to `temp/hosted-demo/auth.json`.
2. MSAL keeps its cache in `sessionStorage`, which storage state does not carry. Dump it to
   `temp/hosted-demo/session-storage.json` (a flat JSON object of keys to values). The spec replays
   it into each page when the file exists.
3. Run the spec. It has its own config, no web server, and is excluded from CI.

```
NS_HOSTED_URL=https://<prefix>-web.azurewebsites.net pnpm --filter @neurosphere/frontend exec playwright test -c playwright.hosted.config.ts
```

It checks the shell, the domain switcher with synthetic domains, overview tiles with data, the map
and the copilot (an answer, or the disabled reason). Everything under `temp/` holds tokens and is
never committed. List the spec offline with `--list` to confirm it is wired.

### S10 Teardown

Only when you decide. The environment is persistent by default and `teardown` is the only removal
path. See section 7.

## 4. Update path (new image tag)

1. Cut and verify the new tag (S8) and record digests.
2. Re-run `plan` with the new `--image-tag`. Read the change list: it should only touch the site
   settings and images. Copy the new hash.
3. Re-run `deploy` with `--approve-plan <new-hash>` and the same `--approve-shared` tokens. The
   register is updated; the secret is left untouched.
4. Restart the web app so nginx re-resolves the API upstream (see Troubleshooting), then run `smoke`.
5. `status` shows drift between the template and the live resources, plus the `delete-after` date.

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py status \
  --subscription <subscription-id> \
  --operator <handle> \
  --integration-subnet-id <hub-snet-functions-id> \
  --private-endpoint-subnet-id <hub-snet-private-endpoints-id> \
  --cosmos-zone-id <cosmos-zone-id> \
  --eventhubs-zone-id <eventhubs-zone-id> \
  --blob-zone-id <blob-zone-id> \
  --webapps-zone-id <webapps-zone-id> \
  --entra-tenant-id <tenant-id> \
  --entra-client-id <api-app-client-id> \
  --copilot-endpoint <foundry-endpoint-url> \
  --image-tag 0.1.0-rc.2 \
  --budget-contact-emails <alert-email> \
  --tag-owner <owner-handle>
```

## 5. Cost (estimate; verify with the Azure pricing calculator)

Single small environment, not a sizing claim. These are planning estimates, not measurements. Key
Vault is on because the API needs the pseudonym key (D4), which adds a fifth private endpoint.

| Resource | SKU / setting | Est. USD/month |
|---|---|---|
| App Service plan (Linux) | B2 x1 (web, api, workers) | ~26 (P0v3 option ~62) |
| Cosmos DB | Serverless, single region, <1 GB, low RU | ~1-10 |
| Event Hubs | Standard, 1 TU, 1 hub, 1 extra consumer group | ~22 |
| Storage | StorageV2 LRS (checkpoints, quarantine) | ~1-2 |
| Private endpoints | 5 (Cosmos, Event Hubs, blob, API site, Key Vault) | ~36.50 + data |
| Log Analytics | PerGB2018, 30 d retention, 1 GB/day cap | <=7 at demo volume |
| Key Vault | Standard, one secret | ~0 |
| AI Search / APIM | not deployed | 0 |
| Cost Management budget | RG budget | 0 |
| **Subtotal in RG** | | **~90-105** |
| Foundry tokens (`mini`) | usage-based, shared account | ~<5 at demo usage, **outside the RG budget** |

The Log Analytics daily cap is 1 GB, the smallest positive integer the module accepts, not the
0.1 GB planned. Real demo volume is far lower, but a worst case would cost more than the table.

Foundry token spend lands on the shared Foundry account and is invisible to the RG budget. Watch it
on that account. The $200/month RG budget (alerts at 50/80/100% actual and 100% forecast) is a
notification, not a spending limit.

Monthly `delete-after` review: the `delete-after` tag starts at deploy date plus 30 days. Once a
month, run `status`, decide whether the demo is still wanted, and if so extend the tag (re-run
`plan` and `deploy` with a new `--tag-delete-after`). If it is not wanted, tear it down.

## 6. Troubleshooting

- `/readyz` is 404 at the frontend. By design (D3): the hosted frontend does not proxy `/readyz` or
  `/healthz`. The smoke asserts it is exactly 404 (also for `/readyz/`).
- API calls through the frontend fail right after deploy. nginx resolves the API upstream once at
  start. Restart the web app after the API private endpoint exists:
  `az webapp restart --resource-group rg-neurosphere-demo --name <prefix>-web`.
- Entra, GHCR or Foundry unreachable from the sites. Route-all is on (D5) for all three sites, as
  Linux apps need it to reach private endpoints. Egress must stay open on `snet-functions` (no route
  table, no outbound Internet deny); preflight checks this. Image pulls use the public route.
- Deploy fails or a site is not private. A management-group Modify policy can flip
  `publicNetworkAccess` (it shows only as `policies/modify/action` in the activity log). The
  post-deploy check re-reads each site and fails on a mismatch. Read failures with
  `az monitor activity-log list --resource-group rg-neurosphere-demo --offset 2h --status Failed`.
- Cosmos 403 with substatus 5300 on create. Entra data-plane tokens cannot create databases or
  containers, so every database and container is in Bicep. Do not create them by script.
- Cosmos is serverless through the `EnableServerless` capability (API `2024-11-15` has no
  `capacityMode`). No container sets throughput. Catalog is a flat `/domain` key while the
  hierarchical-key matrix row is `unverified`; partition keys are immutable, so a mismatch means
  delete and recreate.
- Workers never report healthy. They need `NS_WORKER_HEALTH_HOST=0.0.0.0`; the template sets it.
- Workers run six roles only. The recommendations and evaluation roles read compose-mounted data the
  hosted image lacks, so those records are written by the seeder instead.
- Copilot shows disabled. That is the default (`copilotMode` is `disabled`, `NS_COPILOT_MODE`). The
  Commercial `centralus` `model_gpt_4_1_mini` / `Global Standard` capability row now exists (observed
  2026-11-11, availability only), so the copilot can be enabled: re-run `plan` and `deploy` with
  `--copilot-mode approved_endpoint` plus the endpoint and deployment flags (`deploy` passes every
  template parameter from its own flags, not from `main.bicepparam`). The API's managed identity needs
  `Cognitive Services OpenAI User` on the account. `NS_COPILOT_MODEL_FEATURE` and `NS_COPILOT_SKU` stay
  unverified until a live answer proves them (OPEN). With `approved_endpoint` and no matching row the
  copilot builder fails and blocks `/readyz`. Variables, role and every reason code are in the
  [copilot runbook](../runbooks/copilot.md).
- The API's `/readyz` probes (`NS_PROBE_COSMOS_URL`, `NS_PROBE_EVENTHUBS_HOSTPORT`,
  `NS_PROBE_BLOB_HOSTPORT`) default to the local emulators on `localhost`. The template sets them
  to the deployment's private Cosmos, Event Hubs (AMQPS 5671) and blob hosts from the module
  outputs (through the `probe*` appservice parameters, see section 9). Without them `/readyz`
  stays 503 and the HealthCheckStatus metric reads 0.
- Log Analytics ingestion and query are public (no private link scope). This is deliberate so
  diagnostic settings work; the workspace holds site logs only.
- A short workers restart during deploy is expected. The app-service module is deployed twice (the
  second pass adds the workers' own object id, which exists only after the first).
- `HealthCheckStatus` may have no datapoints right after deploy. Wait a few minutes and re-run
  `smoke`.
- `/subscriptions/...` argument turns into a Windows path. Prefix `MSYS_NO_PATHCONV=1`.
- The script says `neurosphere_core` is not importable. Run it with `uv run python`. A plain run once
  crashed mid-teardown and stranded billable resources.
- `az cosmosdb` is slow and heavy. Run it one command at a time with a bounded wait.
- Key Vault purge protection blocks purging at teardown (expected). The name stays reserved for 90
  days, so a redeploy with the same prefix may need a different `--prefix`.
- Seeding cannot reach a data service. Check the VPN profile (DNS server and suffixes) with
  `Resolve-DnsName`, and that the grant from S6 has propagated.

## 7. Teardown and orphan checks

`teardown` is register-guarded: it removes only resources the ownership register records as created
by NeuroSphere. It never deletes the hub subnet, DNS zones, the Foundry account or the Entra app
object. Order: restore the Entra redirect list (removes only our URI), remove the Foundry role, remove
the seeder roles, disconnect VNet integration, delete the private endpoints, delete the sites and
plan, delete the data services, delete the budget, and delete the resource group only when the
register shows no foreign resource. Disconnecting before deleting matters: a lingering service
association link can block the shared subnet. It refuses with a wrong or missing `--confirm`, and
refuses when the register is unreadable or the group holds an unregistered resource.

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py teardown \
  --subscription <subscription-id> \
  --operator <handle> \
  --confirm <deployment-id>
```

Evidence: `<date>-teardown`.

Platform-managed children (PRP-67). Defender for Storage creates an Event Grid system topic
(`Microsoft.EventGrid/systemTopics`) on the demo storage account. It is security tooling the platform
owns, so teardown classifies it `platform_managed` and never issues a delete for it, in any mode.
The rule is: resource type `microsoft.eventgrid/systemtopics` and a `properties.source` (read only,
`az resource show`) equal to a storage account the register owns, compared case-insensitively. A
name pattern never qualifies. Such a topic is not counted as "not ours", so teardown no longer
refuses on it; it deletes the storage account and records the topic in the evidence (step
`platform-managed`, `details.platform_managed`) as left to the platform. An unreadable source, a
source that is not an owned storage account, or any other unregistered resource still refuses.
The resource group is deleted only when no platform-managed child is still present (a group delete
would remove it too); otherwise that step is `skipped`, and a later `teardown` run removes the group
once the platform has removed the topic with its source. That run is `PARTIAL`, not `PASS`: the
evidence `result` is `PARTIAL`, `details.teardown_incomplete` says why, and the process exits with
code 4 (`EXIT_PARTIAL`), so a pipeline cannot read it as fully clean. Re-run the same `teardown`
command once the platform has removed the topic; that run deletes the group and ends `PASS`, exit
0. A full teardown stays `PASS` (0); a refusal stays 2. Separately, when a run drops register rows
(the seed-access revoke), it now deletes the Cosmos copy of those rows too, tolerating a row already
gone; a failed Cosmos delete is reported with the save problems, never hidden. Assumption: the platform removes the topic with its
source storage account. Live proof of the topic teardown: OPEN (PRP-66).

A refused run (exit 2, nothing changed) now writes `<date>-<command>-refused` evidence: the command,
UTC times, the refusal message and `exit_code` 2. The message has the deployment id, resource group,
subscription, operator and tenant values replaced, and the file names no resource group or site.

Afterwards restore your default `az` subscription and check for leftovers:

- Resource groups: `az group list --query "[?starts_with(name, 'rg-ns-')].name" -o tsv` should list
  nothing from this work (a leftover `rg-ns-*` is a stranded smoke or demo group).
- Hub private endpoints by tag: `az network private-endpoint list --query "[?tags.project=='neurosphere'].name" -o tsv`
  should list nothing.
- Entra: open the API app registration and confirm the hosted SPA redirect URI is gone and the prior
  list is intact.
- Key Vault: a purge-protected vault may remain soft-deleted; that is expected.

Record the result in the teardown evidence.

## 8. Hosted data path (PRP-58)

The hosted profile can run the real data path built by PRP-41, 42, 44 and 15. Everything below is
IaC and scripts only: **the redeploy with these parameters, the G04 run and the hosted ingest
smoke are OPEN** (PRP-64 runs them, each with `NS_LIVE_APPROVED=1` and your per-step approval).

### Parameters (`infra/demo/main.bicep`, `hosted_demo.py plan` and `deploy` flags)

| Parameter | Flag | Default | Effect |
|---|---|---|---|
| `connectorRoles` | `--connector-roles gateway_poll,foundry_discovery,billing_export` | none | Adds the named roles to `NS_WORKER_ROLES` and sets `NS_API_BASE_URL` on the workers to the API upstream |
| `entraRoleMappings` | `--entra-role-mappings-file temp/<file>.json` | empty (mapping off) | Sets `NS_AUTH_ROLE_MAPPINGS` on the API so an Entra app role or group grants a NeuroSphere role; see `docs/runbooks/entra-role-mapping.md` |
| `recommendationsEnabled` | `--recommendations` | off | Adds the `recommendations` role with `NS_WORKER_REC_SOURCE=archive` |
| `foundryAccountIds` | `--foundry-account-ids <arm-id>,...` | none | Foundry User role for the workers identity on each account, at that account's scope only |
| `billingExportStorageAccountId` | `--billing-export-storage-account-id <arm-id>` | none | Storage Blob Data Reader for the workers identity on that storage account only |
| `evaluationPilotDomainId`, `evaluationPilotSubjectId`, `evaluationPilotDatasetIds` | `--evaluation-pilot-*` | idle | The offline evaluation pilot (PRP-16) |

With defaults the deployed settings change only by two store switches: `NS_INGEST_PRODUCER_STORE=true`
(API) and `NS_WORKER_CONNECTOR_CONFIG_SOURCE=auto` (workers). They are inert until the producer
registry and connector configuration (PRP-41, 42) are deployed. No profile turns a connector role
on by default. Connector details (what each role polls) are never IaC: they live in stored
connector configuration. The Key Vault Secrets User role for producer secrets already exists.

The Foundry User role (formerly named Azure AI User; the role definition id is in connector-rbac.bicep,
verified against Microsoft Learn on 2026-11-16) is assigned per account. If the deploying principal
cannot write role assignments on an account in another subscription, run once by an owner of that
account (OPEN, operator action):

```
az role assignment create --assignee-object-id <workers-principal-id> \
  --assignee-principal-type ServicePrincipal \
  --role <foundry-user-role-definition-id> --scope <foundry-account-arm-id>
```

The Cost Management export and the Foundry project are operator-created prerequisites.

### Connector onboarding order (every live step is OPEN)

1. Deploy with the parameters above (OPEN, PRP-64).
2. Grant yourself the admin role (S6 `seed-access` pattern or your Entra group).
3. Create the producer in the admin console (PRP-41 and PRP-57); note that its secret is shown once.
4. Put the producer secret in Key Vault under the reference name the connector config will use (P2S VPN needed).
5. Create the connector configuration in the admin console (PRP-42); the role starts reading it within one refresh interval.
6. Run the G04 gate against a Commercial target (OPEN):

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/g04_connectors_live.py \
  --operator <handle> --budget-cap-usd 5 \
  --approve-step azure-monitor --monitor-workspace-id <workspace-guid> \
  --approve-step foundry-discovery --foundry-project-endpoint <project-endpoint> \
  --approve-step billing-export --billing-account-url <blob-endpoint> \
  --billing-container <container> --billing-manifest-blob <manifest-blob>
```

Exit 2 refused, 3 open, 1 failed, 0 only after a real run. Evidence goes to `docs/evidence/G04/`.

## 9. Probe settings (PRP-67)

The API's `/readyz` checks its dependencies at three targets. Outside `NS_ENV=local` an unset target reports the reason `probe_unconfigured` (no connection to localhost is attempted) and the API stays not ready; under `NS_ENV=local` (or `NS_ENV` unset outside Helm) the emulator localhost defaults apply.

| Target | App Service parameter (`infra/appservice/main.bicep`) | Helm value | API setting |
|---|---|---|---|
| Cosmos DB URL | `probeCosmosUrl` | `probes.cosmosUrl` | `NS_PROBE_COSMOS_URL` |
| Event Hubs host:port (AMQPS) | `probeEventHubsHostPort` | `probes.eventHubsHostPort` | `NS_PROBE_EVENTHUBS_HOSTPORT` |
| Blob host:port | `probeBlobHostPort` | `probes.blobHostPort` | `NS_PROBE_BLOB_HOSTPORT` |

- App Service: each parameter defaults to empty and renders its setting on the API site only, and only when non-empty. `infra/demo/main.bicep` fills them from the module outputs on the second site pass only (the bootstrap pass carries none), so a key is never emitted twice. Do not also set a `NS_PROBE_*` key in `apiAppSettings`.
- Helm: the values are the API's `/readyz` dependency targets, distinct from the per-component `api.probes` container readiness and liveness paths. They render on the API container only. With `probes.required: true` the chart fails when any value is empty or contains `localhost`, naming the value. The CI values set placeholder `.invalid` hosts and `probes.required: true`.
- `env.NS_ENV` is required by the chart, like `env.NS_CLOUD`: a Helm install that does not set it fails to render with a clear message. Use `prod` for a hosted install and `local` only for a dev cluster (emulator defaults). Set `env.NS_ENV` and the three probe values together for a hosted install.
- `probes.required` rejects a value whose host is `localhost`, `127.0.0.1` or `::1` (case-insensitive); a host that merely contains the text, such as `mylocalhost.example.invalid`, is accepted.
- App Service site settings are unique by name by construction: the sources are folded in order into one object, so a later source overrides an earlier one (extra settings such as `apiAppSettings` last) and each name is emitted exactly once.
- OPEN: the live redeploy that proves the probes on a hosted environment (PRP-66).

## 10. Accepted exceptions (PRP-67)

- `dailyQuotaGb: 1` on the Log Analytics workspace. The module takes an int, so the 0.1 GB per day target of the plan cannot be expressed; 1 GB per day is the smallest positive cap.
- Public Log Analytics ingestion and query endpoints. There is no Azure Monitor Private Link Scope (AMPLS) in the demo, and the module's single switch applies to ingestion and query alike. Diagnostic settings need ingestion reachable.
- The two-pass identity flip. The bootstrap pass creates the sites with system-assigned identities and the second pass reads their principals, so the sites restart once on the second pass. This is a known restart, not a fault.
- `publicNetworkAccess` is emitted explicitly (including `Enabled`) at the API, workers and frontend sites, so a redeploy resets a site someone set to `Disabled`. App settings are concatenated in a fixed order with the extra settings (`apiAppSettings` and the like) last; the last entry wins, and a name must never appear twice.

The live redeploy that applies these template changes is OPEN (PRP-66).
