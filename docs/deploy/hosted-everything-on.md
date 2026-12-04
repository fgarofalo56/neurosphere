# Hosted everything-on profile runbook (PRP-82)

Status: the Bicep profile, the pipeline wiring, the signed-in navigation walk and the evidence
validator are built and unit-tested. **No step below was run by PRP-82.** Every live step is OPEN
until an operator runs it, with `NS_LIVE_APPROVED=1` and approval for that step, and the evidence
lands under `docs/evidence/hosted/`. Nothing here is an availability, compliance or authorization
claim. Azure Commercial only.

The `everything-on` profile turns on, on top of the real-tenant mode of PRP-139: the producer store,
the recommendations worker on the archive source, the connector roles and `foundry_discovery`,
Azure AI Search (or the fixture provider, recorded in evidence), the MCP server, the deployment scan,
lifecycle in `dry_run`, and the copilot on an approved Foundry deployment. Write targets and deploy
apply stay off. The repo is public, so every id below is a placeholder.

There is **no seed step and no `seed-access` step** in this runbook. Owner decision D20
(`docs/DECISIONS-LOG.md`): a hosted deployment shows the tenant it is deployed to and starts empty.
The synthetic demo world is local and CI only. The template refuses `everything-on` with
`dataMode` `demo` or the customer id `synthco`, and the evidence validator fails a run directory
that holds a `seed.json`. Real records arrive only through the sources an administrator connects
(see [hosted real tenant](hosted-real-tenant.md)).

Related runbooks: [hosted demo](hosted-demo.md) (first-ever deploy, S1 to S10, teardown) and
[delivery pipeline](delivery.md) (the plan, approval and apply flow used here).

## 1. Prerequisites

- **P2S VPN with vault-suffix DNS.** Cosmos, Event Hubs, Blob and Key Vault are private. The VPN
  profile carries the resolver as its DNS server plus the name suffixes `.documents.azure.com`,
  `.servicebus.windows.net`, `.blob.core.windows.net` and `.vault.azure.net`. Without the vault
  suffix, Key Vault answers publicly and every data-plane step fails. Check with `Resolve-DnsName`
  from a `.ps1` file, not `nslookup` (see the hosted demo runbook, section 2).
- **A deployed hosted environment.** This runbook is the update path through the pipeline. The
  first-ever deploy, `entra-redirect` and the registration file (`temp/hosted-demo/registration.json`)
  come from the hosted demo runbook.
- **Entra user assignment.** The operator who signs in is assigned an app role on the API app
  registration (`admin` to see every page). A user with no role signs in and sees nothing.
- **An approved existing Foundry deployment, Commercial only.** You supply its endpoint and
  deployment name. Never create a deployment, and never change an account the project does not own.
  The hosted profile never uses the `recorded` copilot mode.
- **A spend row and a cap.** Spend on NeuroSphere is pre-authorized by the owner, but the row is
  still logged: record the approval, a cap in USD and the step in the evidence README before the
  first billable step.
- **A search service, or the fixture.** Either name an existing Azure AI Search service (a name only,
  never a host) or leave the provider as `fixture`. The fixture is allowed and is recorded as
  `fixture` in evidence, not hidden.
- Tools: `az` (signed in to the right subscription), `gh`, `uv`, `pnpm`, `docker`, Git Bash.
- Common rules from the hosted demo runbook apply: `NS_LIVE_APPROVED=1` on every live command (the
  scripts exit 2 without it, even for `--help`), `MSYS_NO_PATHCONV=1` on any command with a
  `/subscriptions/...` argument, `uv run python`, and everything under `temp/` holds tokens and is
  never committed.

## 2. Ordered steps

```mermaid
flowchart LR
  vars[1 set repo variables] --> plan[2 plan via workflow]
  plan --> hash[3 review hash, approve]
  hash --> apply[4 apply]
  apply --> grant[5 grant-model-access]
  grant --> verify[6 verify sources]
  verify --> signin[7 sign in, storage state]
  signin --> walk[8 nav walk]
  walk --> build[9 image-build.json]
  build --> validate[10 validate]
  validate --> done[11 teardown or keep]
```

The diagram is Mermaid source only; no SVG was rendered for it.

`<image-tag>` is the release tag without the leading `v` (for example `0.1.0-rc.2`)
everywhere in this runbook: the evidence directory name, `NS_HOSTED_IMAGE_TAG`, the frontend
image tag and `--image-tag`. Only the workflow input `image_tag` also accepts a leading `v`.

### Step 1. Set the repository variables

Set these in the repository settings (Actions, Variables). `deploy-hosted.yml` reads them and passes
a value to `hosted_demo.py` only when it is set. Unset means today's behavior.

| Variable | Value for this profile |
|---|---|
| `NS_HOSTED_PROFILE` | `everything-on` |
| `NS_HOSTED_DATA_MODE` | `real-tenant` (the workflow refuses to run with it unset) |
| `NS_HOSTED_CUSTOMER_ID` | a lowercase slug of your organisation, never `synthco` |
| `NS_HOSTED_COPILOT_MODE` | `approved_endpoint` (or `foundry_agent`); never `disabled` with this profile |
| `NS_HOSTED_COPILOT_DEPLOYMENT` | the name of the approved Foundry deployment |
| `NS_HOSTED_SEARCH_PROVIDER` | `azure` with a search service, otherwise `fixture` |
| `NS_HOSTED_SEARCH_SERVICE` | the existing search service name (a name only); empty with `fixture` |

The copilot endpoint is not a variable. It is the environment secret `NS_COPILOT_ENDPOINT` on both
workflow environments; set it to the approved deployment's endpoint URL. The connector roles come
from the profile itself, so `NS_HOSTED_CONNECTOR_ROLES` stays unset unless you want a narrower list.
The other variables and secrets are the ones in the delivery runbook.

### Step 2. Run the plan through the pipeline

A plan only (`apply` false) needs no reviewer and changes nothing. The tag must be a release cut from
main (`docs/release/release-process.md`).

```
gh workflow run deploy-hosted.yml --ref main -f image_tag=v0.1.0-rc.2 -f apply=false
```

The inputs are `image_tag` (required, the leading `v` is optional) and `apply` (default false). Watch
the run with `gh run list --workflow deploy-hosted.yml`. The what-if is where the profile guards
fire (see Troubleshooting): an empty copilot endpoint, copilot mode `disabled`, a `demo` data mode
or the customer id `synthco` all stop the plan with a message.

The same plan can be run by hand with the same flags the workflow builds, from your workstation:

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py plan \
  --subscription <subscription-id> \
  --operator <handle> \
  --data-mode real-tenant \
  --customer-id <customer-slug> \
  --hosted-profile everything-on \
  --search-provider azure \
  --search-service <search-service-name> \
  --copilot-endpoint <foundry-endpoint-url> \
  --copilot-mode approved_endpoint \
  --copilot-deployment <foundry-deployment-name> \
  --integration-subnet-id <hub-snet-functions-id> \
  --private-endpoint-subnet-id <hub-snet-private-endpoints-id> \
  --cosmos-zone-id <cosmos-zone-id> \
  --eventhubs-zone-id <eventhubs-zone-id> \
  --blob-zone-id <blob-zone-id> \
  --webapps-zone-id <webapps-zone-id> \
  --keyvault-zone-id <keyvault-zone-id> \
  --entra-tenant-id <tenant-id> \
  --entra-client-id <api-app-client-id> \
  --image-tag 0.1.0-rc.2 \
  --budget-contact-emails <alert-email> \
  --tag-owner <owner-handle>
```

### Step 3. Review the plan hash and give the approval

The job summary prints the plan sha256, the change counts and the change types. Read the change list:
for a redeploy it should touch app settings, worker roles and images, not data services. Write the
hash and the date into `plan.json` of the evidence directory (step 10). Approval is two things, both
recorded in the evidence README: your approval of the plan hash, and the reviewer approval of the
protected `hosted-demo` environment in step 4. The spend row and cap from the prerequisites go in the
same README.

### Step 4. Apply

Re-run the workflow with `apply` true. It plans again, waits for a reviewer in the `hosted-demo`
environment, then runs `hosted_demo.py deploy --approve-plan <that run's hash>` with the `hub-subnet`,
`hub-pe`, `hub-dns` and `budget` tokens, restarts the frontend and runs the unauthenticated smoke.
The hash that is approved is the one of the run that applies, so compare it with the hash you reviewed
in step 3 before approving. A different hash means something changed in between: stop.

```
gh workflow run deploy-hosted.yml --ref main -f image_tag=v0.1.0-rc.2 -f apply=true
```

A red smoke fails the job. The deploy evidence is a workflow artifact with short retention and is not
committed.

### Step 5. Grant model access

The workflow never runs `grant-model-access`. It assigns Cognitive Services OpenAI User on the
Foundry account to the API's managed identity, which changes a shared resource. Approval token:
`foundry-role`. Only run it for an account the project owns or has been told to use.

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py grant-model-access \
  --subscription <subscription-id> \
  --operator <handle> \
  --foundry-account-id <foundry-account-id> \
  --approve-shared foundry-role
```

Without this step the copilot answers a typed disabled reason, which the walk records in
`copilot.json`; that outcome is allowed but is reported, not hidden.

### Step 6. Verify the sources and copy `sources.json`

Needs the VPN and `az login`. `verify` reads per-source counts through the API with your token and
the count of synthetic records, which must be zero. A source that was not connected is `OPEN`, never
`PASS`. The registration file does not hold the API host or audience, so name both.

```
NS_LIVE_APPROVED=1 NS_SANDBOX_HOSTED_DEPLOYMENT_ID=<deployment-id> \
  uv run python scripts/gates/hosted_real_tenant.py verify \
  --registration temp/hosted-demo/registration.json \
  --api-host <api-host> \
  --api-audience <api-audience> \
  --domain-ids <domain-id> \
  --propagation-seconds 600
```

It writes `docs/evidence/PRP-139/<date>-verify.json` (counts, states and reason codes only). Make
the run directory and copy that file in as `sources.json`; the validator reads its `sources` object.

```
mkdir -p docs/evidence/hosted/<yyyy-mm-dd>-<image-tag>
cp docs/evidence/PRP-139/<yyyy-mm-dd>-verify.json docs/evidence/hosted/<yyyy-mm-dd>-<image-tag>/sources.json
```

### Step 7. Sign in and capture storage state

Follow step S9 of the [hosted demo runbook](hosted-demo.md#s9-smoke), the manual browser run. In short:
sign in to the web site in a Playwright-controlled browser, save the storage state to
`temp/hosted-demo/auth.json`, and dump MSAL's `sessionStorage` to
`temp/hosted-demo/session-storage.json`, because storage state alone does not carry the sign-in.
Both files hold tokens and are never committed. Be on the VPN.

### Step 8. Run the navigation walk

The walk opens every link of the rendered navigation and every manifest route, and fails on a "not
configured" message, an error boundary, an unexplained 4xx or 5xx, or an empty page whose source
`GET /api/v1/sources/status` reports as connected. `NS_HOSTED_IMAGE_TAG` is required (the deployed
image tag, without the leading `v`). `NS_HOSTED_EVIDENCE_DIR` is resolved from the `frontend`
directory, which is where `pnpm exec` runs, hence the leading `../`. It writes `nav-walk.json`,
`build.json` and `copilot.json` there.

```
NS_HOSTED_URL=https://<web-host> NS_HOSTED_IMAGE_TAG=0.1.0-rc.2 NS_HOSTED_EVIDENCE_DIR=../docs/evidence/hosted/<yyyy-mm-dd>-<image-tag> pnpm --filter @neurosphere/frontend exec playwright test -c playwright.hosted.config.ts hosted-nav-walk
```

List it offline first with `--list` appended to confirm it is wired. The walk is operator-attended
(Entra MFA) and never runs in CI.

### Step 9. Extract `image-build.json`

The evidence validator compares the entry asset hash the site serves (`build.json`) with the hash
inside the deployed frontend image. Take `index.html` out of the image, then hash it:

```
docker run --rm --entrypoint cat ghcr.io/fgarofalo56/neurosphere/frontend:<image-tag> /usr/share/nginx/html/index.html > temp/hosted-demo/index.html
```

```
uv run python scripts/gates/hosted_profile_evidence.py image-build --image-tag <image-tag> --index-html temp/hosted-demo/index.html --out docs/evidence/hosted/<yyyy-mm-dd>-<image-tag>/image-build.json
```

### Step 10. Validate the evidence directory

Write `plan.json` (`plan_hash`, `image_tag`, `date`; the directory name must equal date plus tag) and
a `README.md` (what was run, by whom, the approval wording, the spend row and cap, and which gates
stayed open). Then validate offline:

```
uv run python scripts/gates/hosted_profile_evidence.py validate docs/evidence/hosted/<yyyy-mm-dd>-<image-tag>
```

Exit 0 means valid, 1 lists each problem, 2 means the path is not a directory. It requires the plan
hash and image tag, per-source status counts, a walk with every route passing, a copilot record (or an
explicit `copilot: open` with a reason), and matching served and deployed builds, and it rejects a
GUID, a host, a token or a resource id in any file. See `docs/evidence/hosted/README.md` for the
layout. Commit the directory only after it validates.

### Step 11. Teardown or keep

The environment is persistent by default; keep it. To remove it, use the `teardown` command of the
hosted demo runbook (section 7). The pipeline never runs `teardown`.

```
MSYS_NO_PATHCONV=1 NS_LIVE_APPROVED=1 uv run python scripts/gates/hosted_demo.py teardown \
  --subscription <subscription-id> \
  --operator <handle> \
  --confirm <deployment-id>
```

To go back to the baseline profile instead, set `NS_HOSTED_PROFILE` to `baseline` (or delete it) and
run steps 2 to 4; the what-if shows the setting diff first.

## 3. Troubleshooting

- **Ingest answers 503.** The edge has no producer store, or the producer registry is not deployed.
  Confirm the plan was `everything-on` (it sets `NS_INGEST_PRODUCER_STORE`) and that the redeploy
  applied. A 401 on an unauthenticated ingest call through the frontend is the healthy answer; a 503
  is not. Also check `/readyz` on the API (the probe settings, hosted demo runbook section 9).
- **An empty page whose source is connected.** The walk fails it: the page should have rows. Do not
  loosen `nav-expectations.ts`. Check the source in the admin console and in `verify` (counts), wait
  for the connector refresh interval, then file the defect against the PRP that owns the page. An
  empty page whose source is `not_connected` is allowed, with that source's OPEN reason.
- **Stale build (hash mismatch).** The validator fails when `build.json`, `image-build.json` and the
  plan disagree on the image tag, or the served entry asset hash differs from the image's. The site
  is serving an older build: confirm the apply job finished and the smoke was green, restart the web
  app so it pulls the tag, and re-run the walk and step 9. A browser cache can also serve an old
  entry asset; use a fresh profile.
- **A what-if `fail()` from the profile guards.** The plan stops with one of these messages.
  - needs a non-empty `copilotEndpoint`: set the `NS_COPILOT_ENDPOINT` secret.
  - needs `copilotMode` `approved_endpoint` or `foundry_agent`: set `NS_HOSTED_COPILOT_MODE`.
  - exists only on `dataMode` `real-tenant`: set `NS_HOSTED_DATA_MODE` to `real-tenant`.
  - needs the deployment's own `customerId`, never `synthco`: set `NS_HOSTED_CUSTOMER_ID`.
  `hosted_demo.py` also refuses before any `az` call (exit 2) for the same causes, for
  `--search-provider azure` without `--search-service`, and for a host or path as the service name.
- **`plan` or `deploy` refuses with exit 2.** Nothing changed. Read the message; a refusal evidence
  file is written.
- **Walk cannot sign in.** The storage state and the `sessionStorage` dump are missing or expired;
  repeat step 7. You must be on the VPN.

## 4. Real tenant data versus fixture

- **Real tenant data** is what the sources an administrator connected actually return for this
  tenant: Azure Monitor, Foundry discovery, billing export, gateway polling. It is metadata only and
  capture stays off. The count of synthetic records in `verify` must be zero. Per-source results are
  `PASS`, `FAIL` or `OPEN`, and a source that was not connected is `OPEN` with a reason.
- **A fixture** is anything that stands in for a real service. The only fixture this profile allows
  is the in-process search provider (`NS_SEARCH_PROVIDER=fixture`) when no search service exists. It
  is recorded in the evidence README, never presented as Azure AI Search. The synthetic demo world
  is never loaded into a hosted environment.
- The walk's per-page empty states are the PRP-139 source-aware ones, not a sign that the page is
  broken, as long as the source is recorded `not_connected` or OPEN.

## 5. Copilot

The copilot runs on an approved Foundry deployment through the API's managed identity, with no keys.
The three template parameters, and where each reaches the pipeline:

| Template parameter | Pipeline input | Value |
|---|---|---|
| `copilotEndpoint` | secret `NS_COPILOT_ENDPOINT` (flag `--copilot-endpoint`) | the approved Foundry endpoint URL |
| `copilotDeployment` | variable `NS_HOSTED_COPILOT_DEPLOYMENT` (flag `--copilot-deployment`) | the deployment name |
| `copilotMode` | variable `NS_HOSTED_COPILOT_MODE` (flag `--copilot-mode`) | `approved_endpoint` or `foundry_agent` |

Then run step 5 so the API identity can call the account. With `approved_endpoint` and no matching
capability row the copilot builder fails and blocks `/readyz`; see the
[copilot runbook](../runbooks/copilot.md) for the variables and reason codes. A live turn is OPEN
(PRP-64 also tracks it).

MCP. The profile sets `NS_MCP_RESOURCE_SERVER_URL` to the API site host plus `/mcp` and leaves
`NS_MCP_AUDIENCES` unset, so the server accepts that same URL as the audience. A real Entra token
carries the application ID URI as its audience, so an MCP client signing in through Entra needs that
value accepted instead: the template has no parameter for it today, so this is an OPEN follow-up and
not a step in this runbook. `/mcp` is only reachable on the private API host, never through the web
host, which does not proxy it; MCP clients must be on the VPN and use the API site host.

## 6. Not run by this PRP

PRP-82 ships parameters, the pipeline wiring, the walk, the evidence validator, offline tests and
this runbook. Each item below is OPEN until an operator records it under `docs/evidence/hosted/`:

- Step 1 setting the repository variables and the `NS_COPILOT_ENDPOINT` secret: OPEN.
- Steps 2 to 4 the plan, approval and apply through `deploy-hosted.yml` with `everything-on` on
  `real-tenant`: OPEN.
- Step 5 `grant-model-access`: OPEN.
- Step 6 `hosted_real_tenant.py verify` against the live API: OPEN (the per-source rows are also the
  PRP-139 live gate).
- Steps 7 and 8 the signed-in navigation walk (Entra MFA): OPEN.
- One live copilot turn and one real catalog question: OPEN (also PRP-64).
- Azure AI Search against the real index: OPEN (PRP-60 follow-through).
- Step 9 and the served-build check against the deployed tag: OPEN.
- Step 10 a validated evidence directory: OPEN; no real directory exists in the repository.
- MCP with a real Entra audience: OPEN.
- Throughput on the hosted ingest edge: PRP-84 and PRP-66.
