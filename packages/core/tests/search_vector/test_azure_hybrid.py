"""Azure vector leg against a fake service: pre-filter, scope filter, mismatch, defaults."""

from __future__ import annotations

import math
from collections.abc import AsyncIterator
from typing import Any

import pytest
from neurosphere_core.search.azure import build_filter
from neurosphere_core.search.azure.schema import (
    FIELD_VECTOR,
    catalog_index_definition,
    to_azure_document,
)
from neurosphere_core.search.azure.vector import (
    AzureVectorIndexSink,
    AzureVectorRetriever,
    azure_vector_capability,
)
from neurosphere_core.search.embedding import (
    EmbeddingBudget,
    EmbeddingError,
    EmbeddingService,
    FixtureEmbeddingProvider,
)
from neurosphere_core.search.fixture.index import documents_from_catalog
from neurosphere_core.search.vector import VectorQuery

from .odata_eval import evaluate_filter
from .vec_helpers import agent, cid, domain_doc, make_scope, request

ALPHA, BETA = cid("domain", "alpha"), cid("domain", "beta")


class _Pager:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def __aiter__(self) -> AsyncIterator[dict[str, Any]]:
        async def gen() -> AsyncIterator[dict[str, Any]]:
            for row in self._rows:
                yield row

        return gen()


class FakeVectorService:
    """Pre-filters with the real OData filter, then ranks by cosine; records every call."""

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}
        self.calls: list[dict[str, Any]] = []
        self.uploads: list[list[dict[str, Any]]] = []

    def load(self, entities: list[dict[str, Any]]) -> None:
        for d in documents_from_catalog(entities):
            self.docs[to_azure_document(d)["id"]] = to_azure_document(d)

    async def merge_or_upload_documents(self, documents: list[dict[str, Any]], **_: Any) -> Any:
        self.uploads.append(documents)
        for row in documents:
            self.docs.setdefault(row["id"], {"id": row["id"]}).update(row)
        return [type("R", (), {"succeeded": True})() for _ in documents]

    async def delete_documents(self, documents: list[dict[str, Any]], **_: Any) -> Any:
        return [type("R", (), {"succeeded": True})() for _ in documents]

    async def search(self, search_text: str | None = None, **kwargs: Any) -> _Pager:
        self.calls.append({"search_text": search_text, **kwargs})
        query = kwargs["vector_queries"][0].vector
        rows: list[tuple[float, dict[str, Any]]] = []
        for doc in self.docs.values():
            if not evaluate_filter(kwargs["filter"], doc):  # pre-filter: before any scoring
                continue
            vec = doc.get(FIELD_VECTOR)
            if vec is None:
                continue
            cos = math.sumprod(query, vec) / (math.hypot(*query) * math.hypot(*vec))
            rows.append((cos, doc))
        rows.sort(key=lambda p: -p[0])
        return _Pager([{**d, "@search.score": s} for s, d in rows[: kwargs["top"]]])


def _entities() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = [domain_doc("alpha"), domain_doc("beta")]
    for i in range(4):
        items.append(agent("alpha", f"a{i}", f"invoice dispute resolver {i}"))
        items.append(agent("beta", f"b{i}", f"invoice dispute resolver {i}"))
    return items


async def _loaded() -> tuple[FakeVectorService, FakeEmbedding]:
    fake = FakeVectorService()
    fake.load(_entities())
    provider = FixtureEmbeddingProvider()
    service = EmbeddingService(provider, EmbeddingBudget())
    sink = AzureVectorIndexSink(service, fake, space=provider.space)
    sink.begin_refresh()
    await sink.upsert(documents_from_catalog(_entities()))
    await sink.finish_refresh()
    return fake, FakeEmbedding(service)


class FakeEmbedding:
    def __init__(self, service: EmbeddingService) -> None:
        self.service = service


async def test_vector_query_carries_the_same_scope_filter_and_prefilter() -> None:
    fake, emb = await _loaded()
    scope = make_scope([ALPHA])
    req = request("invoice dispute resolver")
    retriever = AzureVectorRetriever(fake, space=emb.service.space)
    values = await emb.service.embed_query("invoice dispute resolver")
    result = await retriever.query(
        scope, req, VectorQuery(values=values, space=emb.service.space), limit=20
    )
    call = fake.calls[0]
    scope_filter = build_filter(scope, req)
    assert scope_filter is not None
    assert scope_filter in call["filter"]
    assert call["vector_filter_mode"] == "preFilter"
    assert "filter_override" not in call and "filterOverride" not in call
    assert call["search_text"] is None
    assert result.hits
    assert all(":agent:a" in i or ":domain:alpha" in i for i, _ in result.hits)


async def test_out_of_scope_documents_never_come_back_even_if_service_misbehaves() -> None:
    fake, emb = await _loaded()
    scope = make_scope([ALPHA])
    retriever = AzureVectorRetriever(fake, space=emb.service.space)
    original = fake.search

    async def leaky(search_text: str | None = None, **kwargs: Any) -> Any:
        kwargs["filter"] = "cloud eq 'commercial'"  # a broken service ignoring the scope
        return await original(search_text, **kwargs)

    fake.search = leaky  # type: ignore[method-assign]
    values = await emb.service.embed_query("invoice dispute resolver")
    result = await retriever.query(
        scope,
        request("invoice dispute resolver"),
        VectorQuery(values=values, space=emb.service.space),
        limit=50,
    )
    assert result.hits
    assert all(":agent:b" not in i for i, _ in result.hits)


async def test_no_effective_scope_does_not_call_the_service() -> None:
    fake, emb = await _loaded()
    retriever = AzureVectorRetriever(fake, space=emb.service.space)
    values = await emb.service.embed_query("invoice")
    result = await retriever.query(
        make_scope([]),
        request("invoice"),
        VectorQuery(values=values, space=emb.service.space),
        limit=5,
    )
    assert result.hits == ()
    assert fake.calls == []


async def test_other_space_is_refused_and_documents_of_another_model_are_filtered() -> None:
    fake, emb = await _loaded()
    retriever = AzureVectorRetriever(fake, space=emb.service.space)
    other = type(emb.service.space)("another-model", emb.service.space.dimensions, "1")
    values = await emb.service.embed_query("invoice")
    with pytest.raises(EmbeddingError) as info:
        await retriever.query(
            make_scope([ALPHA]),
            request("invoice"),
            VectorQuery(values=values, space=other),
            limit=5,
        )
    assert info.value.reason == "embedding_model_mismatch"
    # A document embedded with another model is excluded by the filter, never compared.
    for doc in fake.docs.values():
        doc["embedding_model"] = "another-model"
    result = await retriever.query(
        make_scope([ALPHA]),
        request("invoice"),
        VectorQuery(values=values, space=emb.service.space),
        limit=5,
    )
    assert result.hits == ()


async def test_sink_writes_only_vector_fields_and_clears_on_skip() -> None:
    fake = FakeVectorService()
    fake.load(_entities())
    provider = FixtureEmbeddingProvider()
    service = EmbeddingService(provider, EmbeddingBudget(max_per_refresh=2, max_per_day=100))
    sink = AzureVectorIndexSink(service, fake, space=provider.space)
    sink.begin_refresh()
    await sink.upsert(documents_from_catalog(_entities()))
    written = [r for batch in fake.uploads for r in batch if r.get(FIELD_VECTOR) is not None]
    cleared = [r for batch in fake.uploads for r in batch if r.get(FIELD_VECTOR) is None]
    assert len(written) == 2
    assert len(cleared) == len(documents_from_catalog(_entities())) - 2
    assert all(
        set(r) == {"id", FIELD_VECTOR, "embedding_model", "embedding_version"} for r in written
    )
    assert sink.pending == len(cleared)
    await sink.delete([cid("agent", "a0")])  # the lexical sink owns deletes: no stub is merged
    assert all(cid("agent", "a0") not in str(batch) for batch in fake.uploads[-1:])


def test_index_definition_is_unchanged_without_vectors() -> None:
    plain = catalog_index_definition("idx").as_dict()
    assert "vectorSearch" not in plain
    assert {f["name"] for f in plain["fields"]} == {
        "id",
        "entity_id",
        "entity",
        "cloud",
        "customer_id",
        "domain_id",
        "text",
    }


def test_index_definition_adds_a_vector_field_and_profile_when_asked() -> None:
    definition = catalog_index_definition("idx", vector_dimensions=64).as_dict()
    by_name = {f["name"]: f for f in definition["fields"]}
    vec = by_name["text_vector"]
    assert vec["type"] == "Collection(Edm.Single)"
    assert vec["dimensions"] == 64
    assert vec["vectorSearchProfile"] == definition["vectorSearch"]["profiles"][0]["name"]
    assert vec.get("filterable") is not True
    assert by_name["embedding_model"]["filterable"] is True


def test_azure_vector_leg_is_disabled_without_a_verified_row() -> None:
    assert azure_vector_capability("government", "usgovarizona").status != "supported"
    assert azure_vector_capability("government", "usgovarizona").reason_code == "not_verified"
    assert azure_vector_capability("commercial", "eastus").status != "supported"
