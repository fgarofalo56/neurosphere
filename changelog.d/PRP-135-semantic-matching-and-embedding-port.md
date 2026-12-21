### Added
- Optional hybrid search: an embedding port (`Disabled` by default, a deterministic `Fixture` provider for tests, and an endpoint provider for an operator-approved model deployment inside the deployment's own cloud, managed identity only), an in-process cosine index, reciprocal rank fusion, and an Azure AI Search vector leg that stays disabled until a verified matrix row exists. Off by default: with no `NS_EMBEDDING_*` setting and `NS_SEARCH_MODE` unset nothing is constructed and results are unchanged (PRP-135).
- Settings `NS_SEARCH_MODE`, `NS_SEARCH_VECTOR_INDEX`, `NS_EMBEDDING_PROVIDER`, `NS_EMBEDDING_ENDPOINT`, `NS_EMBEDDING_DEPLOYMENT`, `NS_EMBEDDING_MODEL`, `NS_EMBEDDING_REGION`, `NS_EMBEDDING_SKU`, `NS_EMBEDDING_DIMENSIONS`, `NS_EMBEDDING_MAX_ITEMS_PER_REFRESH` (2000), `NS_EMBEDDING_MAX_ITEMS_PER_DAY` (20000) and `NS_EMBEDDING_TIMEOUT_MS`, and the optional component `embedding` (PRP-135).
- Search results can say how they were ranked: `ranking`, `signals_used`, `fallback_reason` on the result and `lexical_score`, `vector_score` on each hit; `SearchRequest.mode` can force lexical (PRP-135).
- Capability matrix rows for `text-embedding-3-small` and `text-embedding-3-large` in Commercial Standard and Government regions, observed 2026-12-21 (PRP-135).
- `search_docs` ranks hybrid when given a `HybridDocsSearcher`, and `tests/evals/semantic_retrieval` compares lexical and hybrid on the docs questions. Offline numbers use the Fixture provider and are a plumbing check, not a quality claim (PRP-135).
- Runbook `semantic-search.md` with the verified Microsoft Learn facts, cost caps and open gates (PRP-135).

### Changed
- `CatalogIndexer` calls optional `begin_refresh` and `finish_refresh` hooks on a sink that has them; no existing sink does, so behaviour is unchanged (PRP-135).
