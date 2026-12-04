---
name: PRP-80-copilot-docs-retrieval-and-groundedness
status: shipped
started: 2026-12-03
shipped: 2026-12-04
pr: 481
execution: session
max_lanes: 2
priority: P1
order: 73
review: required
created: 2026-11-16
model: opus
orchestrator_model: opus
implementer_model: sonnet
phase: 7
ns: NS-06
depends_on: [PRP-78-copilot-graph-timeline-and-recommender-tools, PRP-60-search-indexing-hardening]
wave: W31
branch: prp-80-copilot-docs-retrieval
allow_parallel: true
issues: []
---

# PRP-80: Copilot docs retrieval, telemetry summaries and the groundedness set

## Goal
Add the retrieval half of the original copilot: a `search_docs` tool that retrieves, scope-first and lexically, from three sources (the published product documentation, catalog descriptions through the existing authorized search, and per-domain telemetry summaries built from hour and day aggregates) and returns cited passages; a 100-question operator groundedness set with a programmatic judge that runs offline on recorded streams in CI and, operator-gated, against a real model; and Helm values that let a cluster deployment configure the copilot. It is for the operations lead who asks "how do I register a producer?" or "which agents had errors yesterday?" and for the owner who wants the original Phase 3 exit measured instead of assumed. It runs in W31 after PRP-78 (copilot registry, tool wiring module, recorded demo adapter) and PRP-60 (catalog search on Azure AI Search fixed).

Out of scope: graph, timeline and recommender tools, tool-call audit and progress events (PRP-78); a vector or semantic ranking mode (optional later step, clarification 2); the first live model turn and the live groundedness run itself (operator-gated, PRP-64); putting the built docs site into the hosted API image (Dockerfiles are Tier 1; follow-up, see item 8); the public docs assistant (`services/docs-assistant`, unchanged and still separate).

## Why
- Restores original 5e (`git show 9fbf5f4c:docs/PRD.md`): "Conversational interface using retrieval-augmented generation (RAG) over the graph and a vector store of documentation/telemetry summaries", with the criterion "Every factual claim in a copilot answer is grounded in a graph query result or telemetry record, shown as an inline citation/reference" and "Falls back to 'I don't have enough information' rather than hallucinating when retrieval is empty."
- Restores the original Phase 3 exit (`git show 9fbf5f4c:PRP.md`, line 121): "Copilot answers a benchmark set of 100 operator questions with >90% groundedness pass rate; no hallucinated answers in eval set." No copilot groundedness harness exists; the evaluation registry has a `groundedness` dimension (`packages/core/neurosphere_core/evaluation/registry/models.py:48`) but nothing exercises the copilot with it.
- The v1.2 line that removed the store: `PRP.md:14` "Qdrant/Pinecone are historical alternatives, not required GA dependencies." Read with gap analysis section 5 item 3, the capability is restored lexically on what exists: `AuthorizedSearch` (`packages/core/neurosphere_core/search/protocol.py:84`) and `GraphQuery.search` on `app.state.catalog_graph`.
- The copilot imports nothing from `neurosphere_core/search/`; the only docs retrieval is `services/docs-assistant`, which by design "shares nothing with the product" (`services/docs-assistant/README.md`), so the in-product copilot cannot answer how-to questions.
- Helm has no copilot values at all (`infra/helm/values.yaml` has `search:` at line 110 and no `copilot:` block), so a cluster deployment cannot even set `NS_COPILOT_MODE`.
- `docs/PRD.md:50` keeps the "Copilot first token <=3s" target; groundedness evidence on a real model is what makes that number meaningful, and it is OPEN today (PRP-19 completion note: "The live copilot model run is OPEN").

## Acceptance criteria
- [x] Given `NS_COPILOT_DOCS_DIR` pointing at a built docs site (`mkdocs build --site-dir temp/site`), When the model calls `search_docs {term: "register a producer", sources: ["product_docs"]}`, Then the top passages come from the published runbook pages, each cited with kind `document`, a docs URL and the corpus build time; only `*.html` inside the directory are read (symlinks skipped), and the corpus is capped (5000 chunks, 20 MB). Evidence: `services/api/tests/copilot_retrieval_api/test_retrieval_wiring.py:192` (citation kind/url/as_of), `packages/core/tests/copilot_retrieval/test_docs_corpus.py` (symlink, escape, caps), `docs.py:22-23`; measured on the real build 2026-12-04: 1340 passages, 7.3 MB, top hits `runbooks/ingest/#local-compose-dev-only`, `connectors/quickstart/#1-get-a-producer-credential`, `runbooks/ingest/#producer-registry-in-the-store-prp-41`.
- [x] Given no `NS_COPILOT_DOCS_DIR`, the `product_docs` source is reported unavailable (`sections_omitted` reason `docs_corpus_unconfigured`) and the tool still serves the other sources; `/readyz` is unaffected. Evidence: `search_docs.py:265`, `test_retrieval_wiring.py:159,168,180,217`.
- [x] `catalog` source: hits come from `GraphQuery.search` under the caller's scope (descriptions, tags, capabilities of entities in readable domains only); an entity in another domain never influences results. Evidence: `packages/core/tests/copilot_retrieval/test_search_docs.py` (spy sees readable domains and token-normalized term only; foreign node dropped).
- [x] `telemetry_summaries` source: for each readable domain (at most 5, context-narrowed first) the tool builds plain-text summaries per agent from day and hour aggregates (requests, error rate, p95 latency, cost; unknown is "unknown", never 0), cached per customer and domain for 300 s, and cites the aggregate point ids; a caller without `data.read` in a domain gets no summary of it. Evidence: `summaries.py:37`, `packages/core/tests/copilot_retrieval/test_summaries.py` (10 tests), `test_search_docs.py` (preferred-first, cap 5, `data_read_not_held`). Cost is per domain (aggregates hold no per-agent cost); agent text says so.
- [x] `search_docs` arguments are `{term (1-256 chars, tokenized only), sources, limit <= 20}`; scope-shaped keys and unknown keys are refused by the PRP-19 registry rules; it is registered in `build_copilot_registry` only, never in the five-tool default registry used by MCP and reports. Evidence: `test_search_docs.py` (registry refusals, default registry five tools), `test_retrieval_wiring.py:307`.
- [x] The groundedness set has exactly 100 questions in `tests/evals/copilot_groundedness/questions.yaml` across graph access, timeline, agent matching, cost and metrics, docs how-to, out-of-scope and injection categories, each with an expected outcome (`answer` with the record ids that must be cited, or `abstain`/`denied` with a reason) and a recorded stream; the offline run passes 100/100 on recorded streams, and a negative control (fabricated numbers, uncited sentences, foreign handles) fails every case. Evidence: `test_offline_groundedness.py` (100/100, per category 14/12/12/18/18/13/13), `test_judge_negative_control.py`.
- [x] The programmatic judge marks an answer grounded only if every sentence containing a number or an entity name carries a citation, every citation resolves to a record returned in that turn, and every required record id is cited; it reports the pass rate, never a "compliant" or "verified" wording. Evidence: `tests/evals/copilot_groundedness/groundedness_judge.py` and its unit tests.
- [x] The live runner (`pytest -m live`) refuses to start without `NS_LIVE_APPROVED=1` and a configured endpoint, and writes results to `docs/evidence/copilot-groundedness/<date>/` with the pass rate against the >90% target; when it did not run, the completion note says OPEN. Evidence: `test_live_runner_guard.py` (8 tests), `-m live` run skips "OPEN: live run not approved"; the live run is OPEN (completion note).
- [x] The dock renders `document` citations as links to the docs URL and `telemetry_summary` citations with their window. Evidence: `frontend/src/features/copilot/copilot.test.tsx:282,295,311`.
- [x] Helm renders `NS_COPILOT_MODE`, `_ENDPOINT`, `_DEPLOYMENT`, `_API_VERSION`, `_REGION`, `_MODEL_FEATURE`, `_SKU`, `_OAUTH_SCOPE` and `NS_COPILOT_DOCS_DIR` from a `copilot:` values block (default mode `disabled`, never a credential value); `tests/unit/infra/test_helm_render.py` covers it. Evidence: `test_helm_render.py:260` (also `NS_COPILOT_DOCS_BASE_URL`).
- PRP exit: touched suites, injection corpus, ruff, pyright, frontend lint/typecheck/test, helm render test and `validate_planning.py` pass; PR open with CI green; live run written OPEN unless evidenced.

## Clarifications (decided)
| # | Question | Options offered | Decision |
|---|----------|-----------------|----------|
| 1 | Docs corpus boundary | repository Markdown; built site | Built site HTML only, like `services/docs-assistant/docs_assistant/index.py` (published pages only; `exclude_docs` already applied) |
| 2 | Vector store | Azure AI Search vectors; Qdrant; lexical first | Lexical BM25 first (gap analysis section 5 item 3); ASSUMPTION: vectors are an optional later ranking signal behind the same port; PRP-135 (W33) adds the embedding port and hybrid ranking there |
| 3 | Telemetry summaries | indexed by a worker; built on demand | ASSUMPTION: built on demand from aggregates per readable domain with a 300 s cache; no new container or worker role |
| 4 | Groundedness judge | LLM judge (PRP-16); programmatic | Programmatic (citations resolve, claims cited, required ids present); ASSUMPTION: an LLM judge pass can be added later through PRP-16 calibration |
| 5 | What "recorded streams" means | one fixture; per-question transcripts | One scripted transcript per question (tool calls, then an answer citing issued handles) replayed through the real engine and tools on the seeded world |
| 6 | Pass bar offline vs live | assert 90 % both; assert offline only | Offline asserts 100/100 (it tests the pipeline); live reports the measured rate against the >90 % target and is not asserted in CI |
| 7 | Docs in the hosted image | edit Dockerfiles here; follow-up | Follow-up (Dockerfiles are Tier 1 with no W31 owner); hosted reports `docs_corpus_unconfigured` until then |
| 8 | Helm edits | here; serial | Here: nobody owns `infra/helm/**` in W31 (PRP-84 holds it in W32 and rebases on this). If the orchestrator does not grant the Tier-1 edit, follow-up |

## Context manifest

### Files to read first
- `PRPs/backlog/PRP-78-copilot-graph-timeline-and-recommender-tools.md` (or its shipped copy) - "Interfaces provided": `build_copilot_registry`, `neurosphere_api.copilot.tooling.build_tool_ports`, `progress` event (and `RecordedDemoAdapter`, decided by the owner 2026-11-16).
- `packages/core/neurosphere_core/copilot/tools/builtin.py` - `_build_result`, `_readable_domains`, citation rows.
- `services/api/neurosphere_api/copilot/engine.py` - `_tool_content` handles (`:249-275`), `_judge` (`:681-707`).
- `services/docs-assistant/docs_assistant/index.py` - `tokenize`, `_PageParser`, `_chunks_from_html`, `DocsIndex` (pattern only; do not import).
- `packages/core/neurosphere_core/search/protocol.py` and `catalog/protocol.py:412-470` - `GraphSearchRequest`, `GraphQuery.search`.
- `packages/core/neurosphere_core/aggregates/` - `AggregateWindow`, `Grain`, `QueryResult` (as used by `_get_cost_summary`).
- `services/api/tests/copilot_api/copilot_api_harness.py` - world, ports and `ScriptedAdapter`.
- `infra/helm/values.yaml:110-114` and `infra/helm/templates/deployment.yaml` - the `search:` block to copy; `tests/unit/infra/test_helm_render.py`.
- `tests/e2e/copilot/test_first_token.py` - an unmarked engine-level measurement test to imitate for the offline harness.

### Interfaces consumed
- PRP-78: `build_copilot_registry(deps, *, sink, observer)`, `CopilotToolDependencies`, `neurosphere_api.copilot.tooling.build_tool_ports(ctx)`, `CopilotToolAuditor`, `COPILOT_TOOL_NAMES`; `RecordedDemoAdapter` (PRP-78 clarification 6, decided 2026-11-16; this PRP's groundedness harness uses its own scripted transcripts and does not depend on it).
- PRP-60: the catalog search index correct on Azure AI Search (`text` field, encoded keys, worker writes indexed); the `catalog` source uses whatever provider is composed.
- PRP-71: the seeded realistic world the groundedness set is written against (the sandbox world otherwise). PRP-70: catalog `tags`, `capabilities` (indexed text).
- Shipped: `GraphQuery.search` on `app.state.catalog_graph`, `AggregateReader`, the PRP-19 registry, judge and citation rules, the `live` pytest marker (`pyproject.toml:93`). PRP-55, PRP-58 and PRP-60 are treated as shipped.

### Interfaces provided
- Core: `neurosphere_core.copilot.retrieval.docs` (`DocsCorpus.load(site_dir, base_url)`, `DocsPassage`, caps `MAX_DOC_CHUNKS=5000`, `MAX_CORPUS_BYTES=20_000_000`); `neurosphere_core.copilot.retrieval.summaries` (`TelemetrySummaryBuilder`, `SUMMARY_CACHE_SECONDS=300`); tool `neurosphere_core.copilot.tools.search_docs` (`search_docs`, `SearchDocsArgs`, source names `product_docs`, `catalog`, `telemetry_summaries`; citation kinds `document`, `telemetry_summary`).
- API: `neurosphere_api.copilot.retrieval_settings.CopilotRetrievalSettings` (`NS_COPILOT_DOCS_DIR`, `NS_COPILOT_DOCS_BASE_URL`); docs port bound in `tooling.build_tool_ports`.
- Evals: `tests/evals/copilot_groundedness/` (`questions.yaml`, `transcripts/`, `judge.py`, offline and live tests); evidence layout `docs/evidence/copilot-groundedness/<date>/{results.json,README.md}`.
- Helm: `copilot:` values block (`mode`, `endpoint`, `deployment`, `apiVersion`, `region`, `modelFeature`, `sku`, `oauthScope`, `docsDir`).

### Patterns to match
- HTML chunking by heading with symlink skip: `services/docs-assistant/docs_assistant/index.py:72-170`.
- Tool row and citation construction: `builtin.py:177-210`.
- Engine-level offline harness with a scripted adapter: `services/api/tests/copilot_api/copilot_api_harness.py:304-335`.
- Helm env from values with an empty default: `infra/helm/values.yaml:110-114` and its template lines.
- Live test refusing without approval: `services/docs-assistant/tests/test_live_model_smoke.py`.

### Gotchas
- Answers cite `cite_as` handles, not record ids; transcripts must cite handles in issue order (`r1`, `r2`...) of the tool results they request, or the judge abstains `unsupported_citation`.
- Docs text is product-public, but telemetry summaries are domain data: build summaries only after `_readable_domains`, and filter every summary row by domain again (the double filter in `builtin.py`).
- `search_docs.term` is model text: it is tokenized and scored only; never pass it to a provider query syntax (Azure `query_type="simple"` already, `search/azure/client.py:98`); add injection cases with operators and quotes.
- `NS_COPILOT_*` names containing `KEY`, `SECRET` or `PASSWORD` refuse startup (`runtime/builders/copilot.py:99`); the new names avoid them.
- 100 transcripts are data, not code: keep them small JSON/YAML, generated once by a helper script in the eval folder and reviewed; do not generate them at test time.
- The evaluation folder is under the `tests` root (no new CI shard); give it a unique name and no `__init__.py` clash with `tests/e2e/copilot`.
Shared rules and traps: `PRPs/reference/parallel-build-reference.md`.

## Ownership
```ownership
owns:
  - packages/core/neurosphere_core/copilot/retrieval/**
  - packages/core/neurosphere_core/copilot/tools/search_docs.py
  - packages/core/neurosphere_core/copilot/tools/registry.py
  - packages/core/neurosphere_core/copilot/tools/copilot_registry.py
  - packages/core/neurosphere_core/copilot/tools/__init__.py
  - packages/core/tests/copilot_retrieval/**
  - services/api/neurosphere_api/copilot/**
  - services/api/tests/copilot_retrieval_api/**
  - tests/evals/copilot_groundedness/**
  - docs/evidence/copilot-groundedness/**
  - frontend/src/features/copilot/**
  - frontend/tests/mock-api/copilot.ts
  - docs/runbooks/copilot.md
tier1:
  - infra/helm/values.yaml
  - infra/helm/templates/deployment.yaml
  - tests/unit/infra/test_helm_render.py
tier2_appends:
  - mkdocs.yml
must_not_touch:
  - packages/contracts/**
  - packages/core/neurosphere_core/search/**
  - packages/core/neurosphere_core/catalog/**
  - services/api/neurosphere_api/runtime/builders/**
  - services/api/neurosphere_api/mcp/**
  - services/docs-assistant/**
  - infra/bicep/**
  - infra/demo/**
  - infra/appservice/**
  - services/api/Dockerfile
```

## Implementation blueprint

Parallelization: items 1 and 2 are [P] (separate core modules and test files). Item 3 after 1 and 2; item 4 after 3; items 5 and 7 after 4 and [P] with each other; item 6 after 5; item 8 last.

### Item 1 - Docs corpus and lexical index  [P]
- Deliverable: `copilot/retrieval/docs.py`: load a built site directory, chunk by heading, keep the published URL, BM25 scoring, caps, a corpus build timestamp; no network.
- Owned files: `packages/core/neurosphere_core/copilot/retrieval/{__init__,docs}.py`, `packages/core/tests/copilot_retrieval/test_docs_corpus.py`.
- Depends on: none.
- Acceptance criteria: criteria 1 and 2 at the core level; files outside the directory and symlinks are never read (test with a symlink and `..` path).
- Tests: `test_docs_corpus.py` with a small HTML fixture site under the test folder.
- Pattern references: `services/docs-assistant/docs_assistant/index.py:51-235`.

### Item 2 - Telemetry summaries  [P]
- Deliverable: `copilot/retrieval/summaries.py`: per-domain summaries from `MetricsReader` (day and hour grain), unknown kept as unknown, cached 300 s per (customer, domain), point ids kept for citations.
- Owned files: `packages/core/neurosphere_core/copilot/retrieval/summaries.py`, `packages/core/tests/copilot_retrieval/test_summaries.py`.
- Depends on: none.
- Acceptance criteria: criterion 4; a domain absent from the readable set is never queried (spy reader).
- Tests: `test_summaries.py`.
- Pattern references: `builtin.py:256-305` (`_get_cost_summary`).

### Item 3 - `search_docs` tool and registration
- Deliverable: `copilot/tools/search_docs.py` merging the three sources (scope first, then rank, then cap), `sections_omitted`; registration in `build_copilot_registry` when a docs port or catalog graph is bound; injection cases.
- Owned files: `copilot/tools/search_docs.py`, `copilot/tools/registry.py` (registration only), `copilot/tools/__init__.py`, `packages/core/tests/copilot_retrieval/test_search_docs.py`.
- Must NOT touch: the other tool modules (PRP-78).
- Depends on: items 1, 2; PRP-78 merged.
- Acceptance criteria: criteria 3 and 5; default registry still five tools.
- Tests: `test_search_docs.py`, `packages/core/tests/copilot`, `packages/core/tests/copilot_graph_tools`.
- Pattern references: `builtin.py:213-253`.

### Item 4 - API wiring and settings
- Deliverable: `CopilotRetrievalSettings`; docs corpus loaded once at composition through `tooling.build_tool_ports` (failure to load is a logged reason code, never a startup failure); summaries bound to the shared aggregate reader; catalog source bound to `app.state.catalog_graph`.
- Owned files: `services/api/neurosphere_api/copilot/{tooling,retrieval_settings}.py`, `services/api/tests/copilot_retrieval_api/test_wiring.py`.
- Must NOT touch: `runtime/builders/copilot.py` (PRP-78's `build_tool_ports` is the seam).
- Depends on: item 3.
- Acceptance criteria: with and without `NS_COPILOT_DOCS_DIR`; `services/api/tests/copilot_api` and `copilot_tools_api` pass; injection corpus 78/78.
- Tests: `test_wiring.py`, `services/api/tests/copilot_api`, `services/api/tests/copilot_tools_api`.
- Pattern references: PRP-78 `tooling.build_tool_ports`.

### Item 5 - Groundedness set and offline harness  [P]
- Deliverable: 100 questions with categories, expected outcomes and per-question transcripts on the seeded world; `judge.py`; an unmarked test that runs all 100 through the composed engine with the recorded transcripts and the real tools, asserts 100/100, and a negative control that must fail every case; a summary printed by category.
- Owned files: `tests/evals/copilot_groundedness/**`.
- Depends on: item 4.
- Acceptance criteria: criteria 6 and 7.
- Tests: `tests/evals/copilot_groundedness/test_offline_groundedness.py`, `test_judge_negative_control.py`.
- Pattern references: `services/api/tests/copilot_api/copilot_api_harness.py`, `tests/e2e/copilot/test_first_token.py`.

### Item 6 - Live groundedness runner
- Deliverable: `test_live_groundedness.py` (`pytest.mark.live`) using the configured `approved_endpoint` adapter, refusing without `NS_LIVE_APPROVED=1`; writes `results.json` and a README with model, region, date, pass rate, per-category rates and failures; runbook section for the operator.
- Owned files: `tests/evals/copilot_groundedness/test_live_groundedness.py`, `docs/evidence/copilot-groundedness/README.md`, `docs/runbooks/copilot.md`.
- Depends on: item 5.
- Acceptance criteria: criterion 8; the default test selection deselects it.
- Tests: a unit test that the runner refuses without approval.
- Pattern references: `services/docs-assistant/tests/test_live_model_smoke.py`.

### Item 7 - Dock citations  [P]
- Deliverable: document citations as external links (safe `rel`), summary citations with window; mock fixture and unit test.
- Owned files: `frontend/src/features/copilot/**`, `frontend/tests/mock-api/copilot.ts`.
- Depends on: item 4.
- Acceptance criteria: criterion 9; a11y test unchanged.
- Tests: `frontend/src/features/copilot/copilot.test.tsx`.
- Pattern references: `frontend/src/features/copilot/components.tsx:105-115`.

### Item 8 - Helm values and close-out
- Deliverable: the `copilot:` values block and template env lines, plus a render test; if the orchestrator does not grant the Tier-1 edit, file a follow-up instead and record it. Then Tier-3 regeneration (`openapi.json` if status or models changed, `docs/reference/**`, status table, `PRPs/INDEX.md`, `PRPs/EXECUTION-PLAN.md`), `mkdocs.yml` nav line for the evidence README if published, changelog fragment, completion note with env vars, the OPEN live run, and the follow-up for the docs site in the hosted image.
- Owned files: `infra/helm/values.yaml`, `infra/helm/templates/deployment.yaml`, `tests/unit/infra/test_helm_render.py` (Tier 1, as granted), this PRP file, Tier-3 files.
- Depends on: items 1-7.
- Acceptance criteria: criterion 10; validation gates pass.

## Validation gates
```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -q packages/core/tests/copilot packages/core/tests/copilot_graph_tools packages/core/tests/copilot_retrieval services/api/tests/copilot_api services/api/tests/copilot_tools_api services/api/tests/copilot_retrieval_api services/api/tests/mcp_api services/api/tests/reports tests/evals/copilot_groundedness tests/integration/copilot tests/security tests/unit/infra/test_helm_render.py services/api/tests/test_openapi_drift.py tests/docs/test_reference_coverage.py
pnpm --filter @neurosphere/frontend lint
pnpm --filter @neurosphere/frontend typecheck
pnpm --filter @neurosphere/frontend test
python scripts/validate_planning.py
powershell -NoProfile -ExecutionPolicy Bypass -File ~/.claude/hooks/verify-gates.ps1 -Mode full
```
Operator only, not CI: `NS_LIVE_APPROVED=1 uv run pytest -q -m live tests/evals/copilot_groundedness/test_live_groundedness.py`.

## Migration and rollback
No data migration and no container: the docs corpus lives in memory, summaries in a short cache. Turn off: unset `NS_COPILOT_DOCS_DIR` (docs source omitted) or set `NS_COPILOT_MODE=disabled`. Helm values default to `disabled`. Revert the PR to return to PRP-78's tool set.

## Live and open gates
The live groundedness run on a real model (100 questions, >90 % target) and the first-token measurement against a provider need `NS_LIVE_APPROVED=1` and an approved Foundry endpoint; they are OPEN and handed to PRP-64 (a row to add there). Docs retrieval in the hosted environment stays OPEN until the built site is in the image (follow-up).

## NOT building
Vector embeddings or a vector store (PRP-135); an indexing worker for summaries; changes to `services/docs-assistant`; a docs site build inside the API image; LLM-judge scoring of groundedness; copilot usage metrics; MCP exposure of `search_docs`.

## Definition of Ready check
- [x] Every item has owned files declared
- [x] Every item has acceptance criteria and pattern references
- [x] Gates are executable commands, not intentions
- [x] All clarification questions are decided, not guessed (rows 2, 3 and 4 accepted by the owner at plan approval, 2026-12-03; the owner also granted `copilot_registry.py` to item 3, where `build_copilot_registry` actually lives, and the Helm Tier-1 edit to item 8)

## Execution state
| Item | Status | Branch/worktree | Notes |
|---|---|---|---|
| 1 | merged | worktree-agent-a774b048b8ca7264e (sonnet) | c1ecfd61 merged 96fb2c18; 28 passed, ruff/pyright clean; review APPROVE (follow-ups: end-tag scan cost, term length cap) |
| 2 | merged | worktree-agent-af50bd349c5684805 (sonnet) | 5f1100ef merged b76a3ab6 (+4ca30bf2 import sort); 38 passed together; review APPROVE (follow-ups: negative clock delta, unbounded cache) |
| 3 | merged | worktree-agent-a43fb96c7d78a5d7e (sonnet) | a2a2c24c merged 4ff9a17a; 482 passed on integration; review APPROVE (registered via extra_specs seam, copilot_registry.py untouched; import cycle broken with TYPE_CHECKING + lazy constant) |
| 4 | merged | worktree-agent-a898e3fa8485cba06 (sonnet) | 14a37cc7 merged; 3422 passed on branch (only docs/reference drift, regenerated on integration 40d20f90); review APPROVE (follow-up: boundary-aware docs base-url prefix) |
| 5 | merged | worktree-agent-af61e42ea2193ca88 (sonnet) | e8d3c683 merged 27e63c42; 100/100 grounded offline, negative control fails all, gitleaks clean; 233 passed with neighbouring copilot suites; judge renamed groundedness_judge.py; review APPROVE (follow-up: redaction mangles long docs URLs/point ids in model-visible tool content) |
| 6 | merged | worktree-agent-a3e27ed71ce3bbef9 (sonnet) | cafdf785 merged da7951e4 (+f7c25334 placeholder date); 31 passed, `-m live` skips OPEN, tests/docs 151 passed; review APPROVE. Live run itself OPEN (operator, NS_LIVE_APPROVED=1) |
| 7 | merged | worktree-agent-a595fed1f00c2fc37 (sonnet) | 3949932f merged aa43791f; lint/typecheck clean, copilot+static vitest 53 passed on branch (full-suite local timeouts were load-related, CI runs full suite); review APPROVE. Note: owner merged #479 at items 1-2; items 3+ continue on PR 481 |
| 8 | merged | worktree-agent-a8d690b28e4c1384c (sonnet) + orchestrator close-out | Helm ff42afd2 merged 094c6b6c; tests/unit/infra 87 passed on branch, render 18 passed on integration; review APPROVE. Close-out: changelog fragment, follow-ups #482-#485, planning regen; evidence README unpublished (docs/evidence not in mkdocs allowlist) so no nav line |

## Completion note (filled at ship)
- **Date and PR:** shipped 2026-12-04. The PRP shipped in two PRs from one integration branch:
  - PR #479, items 1-2. The owner merged it early, at head 00766f9e (squash f7ba1f85).
  - PR #481, items 3-8.
  - Item merge commits are in the Execution state table. CI on PR #481's head was green: 41 passed and 3 skipped. `mermaid diagrams render` timed out launching Chrome on `docs/ARCHITECTURE.md`, a file this PR doesn't touch, and passed on rerun.
- **Deviations:**
  - `search_docs` is registered through the existing `build_copilot_registry(..., extra_specs=...)` seam. So `copilot_registry.py`, which the owner had granted, was not edited.
  - `search_docs.py` imports `SummaryBatch` under TYPE_CHECKING and `MAX_SUMMARY_DOMAINS` inside the handler. This breaks a real import cycle (summaries → tools.ports → tools/__init__ → search_docs).
  - Owner-approved delta for criterion 9: `CitationView` gained optional `url`, `window_start` and `window_end`. They are filled from the cited record only, and document urls are accepted only under the docs base URL. `openapi.json` and `docs/reference` were regenerated in item 4, not item 8.
  - The judge is `groundedness_judge.py`, renamed from `judge.py` because `neurosphere_core/evaluation/judge.py` exists.
  - Expected reason codes follow the engine.
  - The restricted principal is a finance viewer without `evidence.read` or `audit.read`, because a caller with no `data.read` cannot start a turn.
  - The evaluation world fakes only the aggregate reader, the change log and the agent matcher.
  - The wiring test is named `test_retrieval_wiring.py`, because `test_wiring.py` is taken.
  - Telemetry cost is summarised per domain, because the aggregates hold no per-agent cost.
  - The evidence README is not added to the mkdocs nav, because `docs/evidence` is not in the publish allowlist.
- **Descoped items:** none.
- **OPEN gates:**
  - The live groundedness run on a real model (100 questions, >90 % target) and the copilot first-token measurement on a provider. Both need an operator, `NS_LIVE_APPROVED=1` and an approved Foundry endpoint. Handed to PRP-64 (#485).
  - Docs retrieval in the hosted environment, until the built site ships in the API image (#482). Hosted and cluster deployments report `docs_corpus_unconfigured` until then.
- **Env vars for the operator:**
  - `NS_COPILOT_DOCS_DIR`: a built docs site directory. Unset gives `docs_corpus_unconfigured`.
  - `NS_COPILOT_DOCS_BASE_URL`: defaults to `https://fgarofalo56.github.io/neurosphere/`. It must be https, or http on localhost.
  - Helm `copilot:` block: `mode` (default `disabled`), `endpoint`, `deployment`, `apiVersion`, `region`, `modelFeature`, `sku`, `oauthScope`, `docsDir`, `docsBaseUrl`.
- **Follow-up issues:**
  - #482: the docs site in the API image.
  - #483: redaction mangles long docs URLs and point ids in the model-visible tool content.
  - #484: retrieval hardening, including the parser end-tag scan, the term cap, the summaries cache clock and bound, the boundary-aware base-url prefix and a Helm null guard.
  - #485: a PRP-64 row for the live run.
  - Also fixed on the way: `main`'s jsdom manifest/lockfile mismatch from #399, in #480.
- **Product check:**
  - **Local and compose:** an operator can use docs retrieval without editing code. Run `mkdocs build --site-dir temp/site` and set `NS_COPILOT_DOCS_DIR`. The catalog and telemetry-summary sources work whenever the copilot is enabled.
  - **Cluster:** set Helm `copilot.*`. Docs retrieval needs the site in the image (#482).
  - **The copilot itself:** it still needs `NS_COPILOT_MODE=approved_endpoint` and an approved endpoint. The default is disabled.
