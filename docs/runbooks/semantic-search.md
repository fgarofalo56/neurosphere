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
