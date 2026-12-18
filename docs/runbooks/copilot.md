# Runbook: copilot (model endpoint, readiness and reason codes)

The copilot is the governed chat and report-drafting assistant. It answers read-only questions
through bounded tools and drafts changes that go through the same confirmation and approval path as
the buttons; it never executes a change by itself. It is **off by default** (`NS_COPILOT_MODE=disabled`).
With it off, chat that needs a model and drafting answer 503 `copilot_unconfigured`, and the rest of
the product is unaffected. Related: [runtime-composition.md](runtime-composition.md),
[hosted-demo.md](../deploy/hosted-demo.md).

## Choose a model, region and SKU

The model adapter is gated by the capability matrix
(`packages/core/neurosphere_core/capabilities/data/foundry.yaml`). The builder asks for
`foundry.<NS_COPILOT_MODEL_FEATURE>` with `NS_COPILOT_SKU` in the deployment cloud and
`NS_COPILOT_REGION`. A matching row with `availability: available` enables it. **No row, or an
unverified or unavailable row, means the adapter is disabled with a reason code** (see the table
below); it is never silently allowed.

Commercial rows that exist (documentation-derived, observed 2026-11-11, `model_gpt_4_1_mini`,
version 2025-04-14, quota not captured; availability only, no authorization claimed):

| SKU | Regions |
|---|---|
| Global Standard | brazilsouth, canadaeast, centralus, eastus, eastus2, northcentralus, southcentralus, westus, westus3 |
| Data Zone Standard | centralus, eastus, eastus2, northcentralus, southcentralus, westus, westus3 |

`canadacentral` has no Global Standard row for this model, so it stays disabled. Government rows
are separate (`foundry.model_*` under `usgov*` regions). To use another model, region or SKU, add a
dated row with a cited source first.

## Create the deployment and grant access

1. In the target Foundry or Azure OpenAI account, create a model deployment (for example
   `gpt-4.1-mini`, version 2025-04-14, SKU Global Standard) in a region from the table. Note the
   deployment name and the account endpoint (`https://<account>.openai.azure.com`).
2. Grant the identity the API runs as the **Cognitive Services OpenAI User** role on the account.
   Locally that identity is you (after `az login`); hosted it is the API's managed identity.
   There are no keys: the adapter uses a token credential only.

## Variables (`NS_COPILOT_*`)

Blank values are treated as unset. Never set a key, secret, password or connection-string variable:
the builder refuses any credential-shaped `NS_COPILOT_*` name at startup.

| Variable | Meaning |
|---|---|
| `NS_COPILOT_MODE` | `disabled` (default), `approved_endpoint` or `foundry_agent` |
| `NS_COPILOT_ENDPOINT` | https endpoint of the account; must belong to the deployment cloud |
| `NS_COPILOT_DEPLOYMENT` | deployment name (or agent name for `foundry_agent`) |
| `NS_COPILOT_API_VERSION` | optional API version |
| `NS_COPILOT_REGION` | region used to match the matrix row |
| `NS_COPILOT_MODEL_FEATURE` | matrix feature, for example `model_gpt_4_1_mini` |
| `NS_COPILOT_SKU` | matrix SKU, for example `Global Standard` |
| `NS_COPILOT_OAUTH_SCOPE` | optional token scope; Commercial and Government approved-endpoint have defaults |

`docker-compose.yml` passes all of these through to the API (`NS_COPILOT_MODE` defaults to
`disabled`, the rest to empty).

## Local real-model use

A containerized API has **no `az login`** and no managed identity, so it cannot reach a real model.
Run the API on the host instead, after `az login` (DefaultAzureCredential picks up the Azure CLI
when `NS_ENV=local`). Use the same emulator stack, then start the API from the host with the
variables set:

```bash
az login
docker compose up -d --wait            # emulators only
export NS_COPILOT_MODE=approved_endpoint
export NS_COPILOT_ENDPOINT=https://<account>.openai.azure.com
export NS_COPILOT_DEPLOYMENT=<deployment-name>
export NS_COPILOT_REGION=centralus
export NS_COPILOT_MODEL_FEATURE=model_gpt_4_1_mini
export NS_COPILOT_SKU="Global Standard"
# then start the API on the host as in docs/runbooks/install.md
```

Each model call is a paid call: get operator approval first.

## Recorded demo mode (local only)

`NS_COPILOT_MODE=recorded` composes the recorded demo model (PRP-78) instead of a model endpoint.
It never reaches a model: it replays one of five scripted questions, calls the real tools with the
asker's own scope, and answers **extractively** from those tool results (text and citations come
only from rows the tools returned). Any other question, or a script whose tools return nothing,
gets a fixed abstention with no citations.

- Local only: `NS_ENV` must be `local`. In any other environment `recorded` resolves to
  `misconfigured` and the copilot is not composed.
- Labelled: `GET /api/v1/copilot/status` reports `synthetic: true`, and the dock shows "Recorded
  demo model, not AI". Never present it as a model.
- The five demo questions: "Which agents touch EU customer data?", "Which agents write to the
  Accounts Payable Invoices source?", "What changed in the last hour?", "Which agent should
  summarize a support ticket?", "What did we spend this week?".
- The demo profile turns it on: `infra/dev/demo-profile.env` sets `NS_DEMO_COPILOT_MODE=recorded`,
  which compose maps to `NS_COPILOT_MODE`. The demo settings seed does not store a `copilot` row in
  this mode (a stored row beats the environment and a disabled placeholder would keep it off).
  The demo copilot depends on no stored `copilot` or `search` rows (a disabled `search` row leaves
  the agent matcher without search, so `recommend_agent` disappears); a database seeded before this
  fix keeps them, so reseed it (`make demo-down`, then `make demo-up`). `make demo-check` also
  requires the `agent_matcher` component to be `ok`.
  `make demo-check` requires the status to be `ready` and `synthetic`, then posts one demo question
  and requires a `done` event with a citation.
- Switch to a real endpoint: set `NS_DEMO_COPILOT_MODE=disabled` (or unset `NS_COPILOT_MODE`
  override) and follow "Local real-model use" below; that path is unchanged. Setting
  `NS_DEMO_COPILOT_MODE=disabled` makes the demo check report copilot as `switched_off`.

## Copilot tools

Eight tools are registered (the five built-in ones plus three added by PRP-78). Every call rechecks
the caller's scope; an out-of-scope domain or asset is refused, never widened.

| Tool | Permission | Bounds |
|---|---|---|
| `graph_query` | `data.read` per domain | depth at most 3, 100 nodes, 300 edges, 50 start ids; `grants_access_to` edges are excluded |
| `get_timeline` | `audit.read` for `changes`; `data.read` for `metric_shifts` and `recommendations` | window 5 to 1440 minutes, 100 entries, a section the caller cannot read is listed under `sections_omitted` with a reason; no actor or before/after body |
| `recommend_agent` | `data.read` | at most 5 domains |

The other five are `get_cost_summary`, `get_evidence`, `list_recommendations`, `propose_action` and
`search_catalog`.

### Progress events

The message stream emits `progress` SSE events (`phase` is `model`, `tools` or `checking`, plus
`iteration`) so the dock can show where a turn is. They carry no content.

### Audit

Each tool invocation appends one `copilot.tool_call` record on channel `chat`. The outcome is
`allowed`, `refused` or `failed`. The subject state digest binds the tool, outcome, reason, the
domain ids consulted and the result count; arguments, prompt text and rows are never recorded. The
chain is the domain chain when exactly one domain was consulted, else the customer's read-audit
chain. A failed or unconfigured audit write is logged without values and counted on
`read_audit_stats`; it never changes the answer.

### Governance tools

With the governance policy engine on (`NS_GOVPOLICY_ENABLED`, PRP-105), the copilot and the
NeuroSphere MCP server also get these tools. With it off they are absent from the copilot and
return 503 `capability_unavailable` over MCP; nothing else changes.

| Tool | Permission | What it returns |
|---|---|---|
| `list_policies` | `govpolicy.read` | policies in the domains you can read, filtered by status or policy id, at most 100 rows |
| `list_violations` | `govpolicy.read` | violations filtered by status, severity, rule kind or policy id, at most 100 rows |
| `explain_violation` | `govpolicy.read` | rule kind and parameters, subject, evidence references, first and last seen, count, exception status and a fixed explanation for the rule kind |
| `request_policy_exception` | `action.propose` on the violation's domain | a `policy_exception` review item in state requested; decide it in the review queue |
| `draft_enforcement_mode_change` | `action.propose` on the binding's domain | an `enforcement_mode_change` intent in state drafted; confirm it in the UI |

The tools are metadata only. No tool, result row or argument carries captured content, a content
reference or a principal pseudonym, and the copilot and MCP import graphs cannot reach the
interaction content reader (`tests/security/interaction_access`). The two draft tools only draft:
nothing in chat or MCP confirms, approves or executes, and `enforce` is refused where the point
cannot block (`point_cannot_enforce`).

`search_interactions` (`data.read`) and `get_governance_trail` (`audit.read`) are built but not
bound in a running API yet: their ports need an adapter outside the copilot import graph. Until
then they do not appear in the copilot or in MCP `tools/list`.

Over MCP, every tool call (governance or not) appends one `mcp.tool_call` record on channel `mcp`
with the same fields and rules as `copilot.tool_call` above. Tool-call records are not counted as
changes by `get_timeline`.

## Hosted use

`scripts/gates/hosted_demo.py` takes `--copilot-mode approved_endpoint` with `--copilot-endpoint`
and `--copilot-deployment`; `plan` and `deploy` pass every template parameter from their own flags.
The API's managed identity needs the role above. See
[hosted-demo.md](../deploy/hosted-demo.md).

## Status and readiness

`GET /api/v1/copilot/status` returns the copilot state (`ready`, `disabled` or `failed`) and a
`reason_code` when it is not ready. A `failed` copilot also appears in `/readyz`. Disabled by
choice (`NS_COPILOT_MODE=disabled`) is not a failure.

## Reason codes

| Code | Cause | Fix |
|---|---|---|
| `copilot_unconfigured` | No copilot collaborator is composed (mode disabled, or the app has none); chat/drafting answer 503 | Set `NS_COPILOT_MODE` and the variables above, restart |
| `misconfigured` | Mode set but endpoint, deployment, region or model feature missing, or a value fails validation | Set all of `NS_COPILOT_ENDPOINT`, `_DEPLOYMENT`, `_REGION`, `_MODEL_FEATURE`; check the deployment-name pattern |
| `endpoint_missing` | No endpoint configured | Set `NS_COPILOT_ENDPOINT` |
| `endpoint_invalid` | Endpoint is not https, has no host, or embeds credentials | Use `https://<account>.openai.azure.com` with no userinfo |
| `endpoint_cloud_mismatch` | Endpoint host belongs to the other cloud (Commercial host in Government, or the reverse) | Use an endpoint from the deployment's own cloud; Government never uses Commercial |
| `endpoint_not_approved` | Commercial host is not an approved Azure AI suffix (`.openai.azure.com`, `.services.ai.azure.com`, `.cognitiveservices.azure.com`) | Use an approved host |
| `endpoint_refused` | The builder could not accept the endpoint and no more specific code applied | Check the endpoint against the two rows above |
| `model_feature_missing` | `NS_COPILOT_MODEL_FEATURE` unset, so availability is unverified | Set it to a matrix feature |
| `not_verified` | No matrix row (or an unverified row) for the model, cloud, region and SKU | Pick a region and SKU with a row, or add a dated row with a cited source |
| `not_available_in_region` / `not_available_in_cloud` | The matrix row says the model is unavailable there | Choose another region or SKU |
| `preview_only` | The row is preview and preview is not allowed | Use a GA model or region |
| `not_configured` | That adapter kind has no configuration | Configure it, or ignore if unused |
| `capability_unavailable` | Generic matrix refusal, or an adapter created while disabled | Read the `reason` on `/api/v1/copilot/status` |
| `credential_required` | A REST adapter was built without a token credential | Internal; check the credential wiring at startup |
| `token_scope_required` | `foundry_agent` in Government has no default scope | Set `NS_COPILOT_OAUTH_SCOPE` |
| `copilot_conversation_store_invalid` | The conversation store override has the wrong type | Fix the store wiring |
| `model_adapter_invalid` | The adapter override has the wrong type | Fix the adapter wiring |

## Government

Government deployments accept Government endpoints only (`.azure.us`, `.usgovcloudapi.net`). A
Commercial endpoint is refused with `endpoint_cloud_mismatch` and Government data is never routed to
Commercial. Commercial matrix rows are never consulted for a Government deployment. The Foundry
Agent adapter stays disabled in Government until `foundry.agent_function_calling` is verified.

## Groundedness evaluation

A fixed set of 100 operator questions (graph access, timeline, agent matching, cost and metrics,
docs how-to, out of scope, injection) measures whether answers are cited and whether the copilot
stops where it must. The set, the seeded synthetic world and the programmatic judge live in
`tests/evals/copilot_groundedness`.

**Offline check** (scripted model, no network, runs in CI). It proves the pipeline: tools, citation
handles, abstention and denial all behave, and every one of the 100 turns passes the judge.

```bash
uv run pytest -q tests/evals/copilot_groundedness
```

**Live run** (operator only, paid model calls). It replays the same 100 questions through the same
engine, tools and judge, but with the real `approved_endpoint` adapter built from the variables in
"Variables" above and your `az login` identity (no key). It refuses, and is reported OPEN, unless
`NS_LIVE_APPROVED=1` and `NS_COPILOT_MODE=approved_endpoint` with `NS_COPILOT_ENDPOINT`,
`NS_COPILOT_DEPLOYMENT`, `NS_COPILOT_REGION` and `NS_COPILOT_MODEL_FEATURE` set, and the capability
matrix enables that region and model.

```bash
az login
export NS_COPILOT_MODE=approved_endpoint
export NS_COPILOT_ENDPOINT=https://<account>.openai.azure.com
export NS_COPILOT_DEPLOYMENT=<deployment-name>
export NS_COPILOT_REGION=centralus
export NS_COPILOT_MODEL_FEATURE=model_gpt_4_1_mini
export NS_COPILOT_SKU="Global Standard"
NS_LIVE_APPROVED=1 uv run pytest -q -m live tests/evals/copilot_groundedness/test_live_groundedness.py
```

Evidence lands in `docs/evidence/copilot-groundedness/<YYYY-MM-DD>/` as `results.json` and
`README.md`. The README states the pass rate against the target of more than 90 percent, a
per-category table and the failed questions with the judge's reasons; `results.json` also holds the
deployment, region, API version and first-token latency. The run records the rate and does not
assert it: it fails only when the harness itself breaks. A rate at or below the target is a result
to act on (read the failures list, fix the tool or prompt, run again), not a defect in the runner.
The endpoint URL is never written to the evidence. Until a dated folder exists the live run is
**OPEN**.

### Product docs retrieval

The `search_docs` tool reads a built docs site. Build it and point the API at it:

```bash
mkdocs build --site-dir temp/site
export NS_COPILOT_DOCS_DIR=temp/site
export NS_COPILOT_DOCS_BASE_URL=https://<docs-host>/neurosphere/
```

`NS_COPILOT_DOCS_DIR` unset or blank leaves the source unconfigured: the tool answers
`docs_corpus_unconfigured` and the copilot abstains instead of guessing. `NS_COPILOT_DOCS_BASE_URL`
is the public site root the citation links point at (https only); it defaults to the project docs
site.

## Open gate

A live answer from a real model has **not** been run: it needs an operator-approved environment and
`NS_LIVE_APPROVED=1`. The Foundry Responses wire shape is documentation-derived. Matrix rows state
availability only; they are not an authorization or compliance claim. Tracked under G01 and G05 in
[RESEARCH-AND-GATES.md](../RESEARCH-AND-GATES.md).

The first real-model turn that uses the PRP-78 tools (`graph_query`, `get_timeline`,
`recommend_agent`) is **OPEN**, handed to PRP-64. Only the recorded demo model has exercised them
end to end.
