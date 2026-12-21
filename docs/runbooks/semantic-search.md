# Semantic search and the embedding port

NeuroSphere search is lexical (BM25) by default and everywhere. This runbook covers the optional
hybrid mode: meaning-based matching that an operator turns on with an embedding model deployed
inside the deployment's own cloud boundary. Nothing here is on by default, nothing here is paid
until an operator approves a deployment, and every search result says which signals ranked it.

Status: the offline plumbing is built and tested with a deterministic Fixture provider. No live
embedding call and no live Azure AI Search vector query has run (see "Open gates"). Nothing in this
runbook claims hybrid ranking is better than lexical ranking; a quality statement needs the live
evaluation. NeuroSphere is not FedRAMP authorized; the authorizing official decides.

## Verified facts

Retrieved from Microsoft Learn on 2026-12-21. Anything not listed here was not found, and the
behaviour that depends on it stays disabled.

### Azure AI Search: vector fields and index updates

| Fact | Value | Source |
|---|---|---|
| Vector field type | `Collection(Edm.Single)` is the most common type for embedding models | https://learn.microsoft.com/azure/search/vector-search-how-to-create-index |
| Required vector field properties | `type`, `dimensions` (what the model produces), `vectorSearchProfile`, and `searchable: true` | https://learn.microsoft.com/azure/search/vector-search-how-to-create-index |
| Vector field restrictions | Not filterable, facetable or sortable; no analyzers, normalizers or synonym maps | https://learn.microsoft.com/azure/search/vector-store |
| Vector configuration | `vectorSearch.algorithms` (HNSW or exhaustive KNN), optional compressions, and `vectorSearch.profiles` combining them | https://learn.microsoft.com/azure/search/vector-search-how-to-create-index |
| Update without rebuild | Adding new fields, and new vector configurations assigned to new fields, needs no rebuild. Changing or deleting an existing field often needs a drop and full rebuild | https://learn.microsoft.com/azure/search/vector-search-how-to-create-index |
| Existing indexes | If the service supports vector search, both existing and new indexes can hold vector fields | https://learn.microsoft.com/azure/search/search-faq-frequently-asked-questions |
| Service support | Most existing services support vector search. Index creation with vector fields can fail on a small subset of services created before 2019-01-01, which need a new service | https://learn.microsoft.com/azure/search/search-faq-frequently-asked-questions |
| Tier required | Not found as a tier rule on the pages fetched | not found |

Decision: the vector field is added to the catalog index definition only when hybrid is enabled. A
failed index update degrades search to lexical with a reason and never errors a search. If an
operator prefers not to update the live index in place, `NS_SEARCH_VECTOR_INDEX` names a separate
index that the existing indexer refills.

### Azure AI Search: vector queries, hybrid and filters

| Fact | Value | Source |
|---|---|---|
| Hybrid request shape | One request carrying both `search` and `vectorQueries`; full-text and vector run in parallel and are merged with Reciprocal Rank Fusion | https://learn.microsoft.com/azure/search/hybrid-search-overview |
| Hybrid score | The result is ranked by RRF; RRF scores can look low even for a strong match (example 0.0328 against 0.8399 cosine) | https://learn.microsoft.com/azure/search/hybrid-search-how-to-query |
| Vector query parameters | `vectorQueries` array; each has `kind` (`vector` for a supplied embedding), the vector, `fields` and `k` | https://learn.microsoft.com/azure/search/vector-search-how-to-query |
| Filters | Apply to filterable nonvector fields | https://learn.microsoft.com/azure/search/vector-search-filters |
| `vectorFilterMode` | `preFilter` (recommended), `postFilter`, `strictPostFilter` (preview) | https://learn.microsoft.com/azure/search/vector-search-filters |
| `preFilter` | The filter is applied during HNSW traversal on each shard, and k results are returned if they exist. For very selective filters `exhaustive: true` is suggested | https://learn.microsoft.com/azure/search/vector-search-filters |
| `postFilter` risk | False negatives for highly selective filters or a small k | https://learn.microsoft.com/azure/search/vector-search-filters |
| Default mode | `preFilter` for indexes created after about 2023-10-15; older indexes default to `postFilter` and need recreating to use `preFilter`. A query with `preFilter` fails on an index that does not support it | https://learn.microsoft.com/azure/search/vector-search-filters |
| `filterOverride` (preview) | Fully overrides the global filter, including filters used for security trimming | https://learn.microsoft.com/azure/search/hybrid-search-how-to-query |
| Similarity metrics | Cosine, Euclidean, dot product | https://learn.microsoft.com/azure/search/hybrid-search-how-to-query |

Decisions:

- Azure returns one fused `@search.score` from a hybrid request, so per-hit lexical and vector scores
  are not available from it. The Azure adapter therefore runs the lexical request (unchanged) and a
  vector-only request separately, both carrying the same authorization and domain filter, and fuses
  them in this process with the same RRF the fixture backend uses. Azure's server-side fusion is
  not relied on.
- The vector request uses `vectorFilterMode` `preFilter` and never `postFilter` or `strictPostFilter`.
  `filterOverride` is never used. An index that rejects `preFilter` (an older index) disables the
  vector leg for that index and search stays lexical.
- The installed `azure-search-documents` 12.1.0 exposes `VectorizedQuery`, the `vector_queries` and
  `vector_filter_mode` search arguments and `VectorFilterMode` with `PRE_FILTER` and `POST_FILTER`
  (it has no strict post filter value, which this PRP does not use).

### Embedding model endpoint (Azure OpenAI in Foundry Models)

| Fact | Value | Source |
|---|---|---|
| Route | `POST https://{resource}.openai.azure.com/openai/deployments/{deployment}/embeddings?api-version=2024-10-21` | https://learn.microsoft.com/azure/foundry/openai/reference |
| Request body | `input` (string or array), optional `dimensions` (text-embedding-3 and later), `encoding_format` (`float` default or `base64`), `user` | https://learn.microsoft.com/rest/api/microsoft-foundry/azureopenai/embeddings |
| Per-input limit | 8,192 input tokens per input | https://learn.microsoft.com/azure/foundry/openai/how-to/embeddings |
| Array limit | 2,048 inputs per request | https://learn.microsoft.com/azure/foundry/openai/how-to/embeddings |
| Aggregate limit | 300,000 tokens across all inputs of one request; above it the request fails with HTTP 400 | https://learn.microsoft.com/azure/foundry/openai/how-to/embeddings |
| Dimensions | text-embedding-3-small 1,536; text-embedding-3-large 3,072; text-embedding-ada-002 1,536 | https://learn.microsoft.com/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure |
| Entra role | `Cognitive Services OpenAI User` on the resource (403 otherwise) | https://learn.microsoft.com/azure/foundry/openai/how-to/embeddings |
| Commercial token scope | `https://cognitiveservices.azure.com/.default` | https://learn.microsoft.com/javascript/api/overview/azure/openai-readme |
| Government token scope | `https://cognitiveservices.azure.us/.default` | https://learn.microsoft.com/dotnet/api/overview/azure/ai.openai-readme |
| Government service endpoint | `openai.azure.us` | https://learn.microsoft.com/azure/ai-foundry/openai/azure-government |
| Quota numbers | Not found (quotas page not fetched) | not found |

Decisions: the provider calls the deployments route above with `api-version` 2024-10-21 and an Entra
token (managed identity, no key). It does not use the `/openai/v1/embeddings` route, because that
route uses a different token audience whose Government equivalent was not found. The host must be
`*.openai.azure.com` in Commercial and `*.openai.azure.us` in Government. A Government deployment
never falls back to a Commercial host.

### Embedding model availability

Commercial, Standard (regional) deployments, from the region availability page
https://learn.microsoft.com/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure-region-availability:

| Model (version 1) | Regions |
|---|---|
| text-embedding-3-small | canadaeast, eastus, eastus2, westus |
| text-embedding-3-large | canadaeast, eastus, eastus2, westus3 |

Global Standard and Data Zone Standard rows also exist for both models in many regions on that
page. A Global deployment can process data outside the resource's region, so only Standard
(regional) rows count as inside the boundary here. That is our assumption, not a statement from the
page.

Government, from https://learn.microsoft.com/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure-gov:

| Model (version 1) | Standard | Data Zone Standard |
|---|---|---|
| text-embedding-3-small | usgovarizona (not usgovvirginia) | usgovarizona, usgovvirginia |
| text-embedding-3-large | usgovarizona (not usgovvirginia) | usgovarizona, usgovvirginia |

Azure AI Search vector search in Azure Government: not found. The matrix row
`ai_search.vector_search.government.global.any` stays `unverified`, so the Azure vector leg is
disabled in Government with `embedding_capability_unavailable` and search stays lexical there.
Azure AI Search vector search in Commercial has no per-region statement either; there is no
Commercial matrix row, so the Azure vector leg is also disabled in Commercial until the live run
(PRP-64) records one. The in-process cosine index is the only vector backend that runs today.

Matrix rows added (`packages/core/neurosphere_core/capabilities/data/foundry.yaml`, observed
2026-12-21): features `model_text_embedding_3_small` and `model_text_embedding_3_large` for
Commercial Standard in the regions above, and for Government Standard in usgovarizona and Data Zone
Standard in both Government regions. `ga_status` is `unverified` on every row because the pages
fetched do not state a maturity.

### Backend decisions

| Backend | Decision |
|---|---|
| In-process cosine index (fixture, small deployments) | Built. Runs with any provider that is on |
| Azure AI Search vector leg | Built and tested offline against a fake service; disabled in practice (no verified row). Live run is open |
| Embedding endpoint provider | Built and tested against recorded HTTP; disabled unless the matrix row for the model, cloud and region is supported |
| `pgvector` | Not built. The `VectorRetriever` protocol is the seam for PRP-91; nothing here is verified about PostgreSQL vector support |

## Turning it on

Nothing below is needed for lexical search, which stays the default and the fallback on every
platform. Hybrid needs two things: an approved embedding deployment and the search mode switch.

| Setting | Default | Meaning |
|---|---|---|
| `NS_SEARCH_MODE` | `lexical` | `hybrid` composes lexical plus vector ranking, only when the embedding provider is healthy |
| `NS_SEARCH_VECTOR_INDEX` | unset | Separate Azure index name for the vector leg, so the lexical index is left alone |
| `NS_EMBEDDING_PROVIDER` | `none` | `none`, `fixture` (deterministic hash vectors, test and local use only) or `endpoint` |
| `NS_EMBEDDING_ENDPOINT` | unset | `https://{resource}.openai.azure.com` (Commercial) or `https://{resource}.openai.azure.us` (Government); no path, port or credentials |
| `NS_EMBEDDING_DEPLOYMENT` | unset | Deployment name of the embedding model |
| `NS_EMBEDDING_MODEL` | `text-embedding-3-small` | Or `text-embedding-3-large` |
| `NS_EMBEDDING_REGION` | unset | Region of the deployment, used for the capability lookup |
| `NS_EMBEDDING_SKU` | `Regional Standard` | Or `Data Zone Standard` |
| `NS_EMBEDDING_DIMENSIONS` | model default | Optional smaller output size |
| `NS_EMBEDDING_MAX_ITEMS_PER_REFRESH` | 2000 | Cap per index refresh, per API process (owner decision GD-30); see "Cost control" |
| `NS_EMBEDDING_MAX_ITEMS_PER_DAY` | 20000 | Cap per UTC day, queries included, per API process; resets when the process restarts (owner decision GD-30); see "Cost control" |
| `NS_EMBEDDING_TIMEOUT_MS` | 1500 | Budget for one query embedding |

What an operator must approve before turning it on: the embedding deployment (it is paid), the
endpoint host inside the deployment's own cloud, and the two caps. The identity running the API
needs `Cognitive Services OpenAI User` on the resource. There is no key setting: access is by
managed identity only.

### What the readiness page shows

The optional component `embedding` is `ok` when a provider is composed, `disabled` when it is off or
not allowed, and `failed` only for malformed settings (`embedding_settings_invalid`). A provider
that is not allowed is never a readiness failure; its reason is on `app.state.embedding_runtime`
and in the log: `embedding_capability_unavailable` (no supported matrix row for the model, cloud,
region and SKU), `embedding_endpoint_cloud_mismatch`, `embedding_endpoint_not_approved`,
`embedding_endpoint_invalid`, `embedding_deployment_missing`, `embedding_region_missing`,
`embedding_credential_missing`. `SearchRuntime.hybrid_reason` says why hybrid was not composed.

### What a search says about itself

A hybrid search result carries `ranking` (`hybrid` or `lexical`), `signals_used` (`lexical`,
`embedding`) and, after a fallback, `fallback_reason`. Each hit has `lexical_score` and
`vector_score` (null when that leg did not return it). The reasons are `embedding_timeout` (the
result is also marked partial), `embedding_budget_exhausted`, `embedding_model_mismatch`,
`embedding_provider_error` and `embedding_disabled`. A search never errors because of embeddings.
The catalog search API does not return these fields today (see "Not done").

## Cost control

Spend is capped before a call, not after. Each refresh may embed at most
`NS_EMBEDDING_MAX_ITEMS_PER_REFRESH` documents and each UTC day at most
`NS_EMBEDDING_MAX_ITEMS_PER_DAY` texts. Documents past a cap stay searchable lexically; they are
remembered and retried at the end of the next refresh. Unchanged text is never embedded twice
(a content-hash cache, keyed by model and text, holds digests only). Requests respect the vendor
limits: at most 2,048 inputs, 300,000 tokens per request and 8,192 tokens per input (longer
inputs are truncated). The token count is an estimate that errs high (one token per three bytes).
The first refresh of a large catalog can exhaust the cap; the counter is visible in the log as
counts, and no text, id or vector is logged.

The caps and the cache live in memory in each API process. They are not shared between replicas
and they reset when a process restarts. The real ceiling is therefore the number of API replicas
times `NS_EMBEDDING_MAX_ITEMS_PER_DAY` per UTC day, and every restart can re-embed up to
`NS_EMBEDDING_MAX_ITEMS_PER_REFRESH` documents, because the cache starts empty. Until the counter
is shared (issue 687), run one API replica while embeddings are on, set the caps with the replica
count in mind, and watch the counter in the log after restarts. A cap that has to hold for the
whole deployment is not provided today.

## Authorization and content

Both legs trim by scope before ranking, so a document the caller cannot read cannot appear, move
a fused rank, change `matched` or `partial`. The in-process index filters before scoring; the Azure
leg carries the same OData filter in `preFilter` mode. Only three kinds of text reach the model
endpoint: catalog entity text already indexed for search, docs passages, and task or query text.
Interaction records, captured content, audit payloads and telemetry bodies are refused by type.
Catalog descriptions can be sensitive to a customer, which is why the endpoint must be inside the
deployment's cloud and approved by the operator.

## Index change on Azure

The vector field (`text_vector`, with `embedding_model` and `embedding_version`) is added to the
index definition only when the Azure vector leg is composed, which needs a supported
`ai_search.vector_search` matrix row. None is supported today, so no index changes. When one is:
adding fields needs no rebuild per the verified facts, but an index created before about
2023-10-15 does not support `preFilter` and must be recreated; set `NS_SEARCH_VECTOR_INDEX` to a new
name and let the existing indexer fill it. Roll back by unsetting `NS_SEARCH_MODE` and
`NS_EMBEDDING_PROVIDER`; the vector fields are then ignored. Deleting a vector index is an operator
step.

## In-process index size

Measured on a developer machine with 10,000 in-scope documents (one run, 15 queries, pure Python
over normalised vectors): 64 dimensions p95 about 70 ms; 1,536 dimensions p95 about 590 ms. Treat
the in-process index as small-deployment only; at 1,536 dimensions and a few thousand documents it
is already a large share of a one second search budget. The candidate cap is 20,000 documents.

## Offline evaluation

`tests/evals/semantic_retrieval` runs the PRP-80 `docs_howto` questions through BM25 and through
hybrid and writes recall at 1, 3 and 5 and the rank of the expected source to
`docs/evidence/semantic-retrieval/2026-12-21/results.json`. With the Fixture provider this is a
plumbing check, not a quality claim: the hash vectors are not a semantic model, and the numbers
there show only that both legs, the fusion and the metrics run and repeat exactly. A quality
statement needs the live run with a real deployment, which is open.

## Open gates

| Gate | Status | Owner |
|---|---|---|
| Live embedding call against an approved deployment, and a quality evaluation with real embeddings | OPEN (needs `NS_LIVE_APPROVED=1`, a paid deployment, the item cap and expected cost stated first) | PRP-136 |
| Live Azure AI Search vector query, `preFilter` behaviour on a real index, 10,000 document latency | OPEN | PRP-64 |
| Azure AI Search vector search in Azure Government | Not found in the documentation; stays disabled | none |

## Not done

- The agent matcher's `embedding` signal is only a pure function (`matching/embedding_signal.py`).
  Wiring it needs `embedding` added to the contract enum `signal_name` (and room in
  `signals_unavailable`, now at its maximum of 8), and edits to `matching/service.py` and
  `matching/settings.py`.
- `search_docs` ranks hybrid when it is given a `HybridDocsSearcher`; the API composition that
  builds the docs corpus (`neurosphere_api/copilot/tooling.py`) does not construct one yet.
- The catalog search response (`GraphResult`) does not carry `ranking`, `signals_used` or
  `fallback_reason`; they are on `SearchResult` inside the process.
- `AgentVectorSimilarity` is not wired into the duplicates worker role.
- `pgvector` for PRP-91: the `VectorRetriever` protocol is the seam; nothing is built or verified.
