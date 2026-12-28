"""PRP-80 item 3: the ``search_docs`` copilot tool."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.catalog.protocol import GraphResult, GraphSearchRequest
from neurosphere_core.copilot.retrieval import (
    DocsCorpus,
    DocsPassage,
    SummaryBatch,
    TelemetrySummary,
    tokenize,
)
from neurosphere_core.copilot.tools import (
    SEARCH_DOCS_TOOL,
    TOOL_NAMES,
    ArgumentNotAllowedError,
    CopilotToolDependencies,
    ScopeArgumentRefusedError,
    ToolDependencies,
    ToolPermissionError,
    ToolRegistry,
    ToolResult,
    build_copilot_registry,
    build_default_registry,
    search_docs_spec,
)
from neurosphere_core.copilot.tools.search_docs import _catalog_rows  # pyright: ignore[reportPrivateUsage]
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.scope import IdentityScope

SCHEMAS = Path(__file__).resolve().parents[4] / "packages" / "contracts" / "schemas"
VALID = SCHEMAS / "catalog" / "v1" / "examples" / "valid"
FIXTURE = Path(__file__).parent / "fixtures" / "docs_site"
BASE = "https://docs.example.invalid/neurosphere/"
NS = "acme"
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
BUILT = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)


def _dom(name: str) -> str:
    return f"commercial:{NS}:neurosphere:domain:{name}"


DOM_A, DOM_B, DOM_C = _dom("a"), _dom("b"), _dom("c")


def _scope(roles: list[tuple[str, list[str]]], allowed: list[str]) -> IdentityScope:
    contract = ContractScope.model_validate(
        {
            "schema_version": "1.0.0",
            "cloud": "commercial",
            "customer_id": NS,
            "principal": {
                "principal_id": f"commercial:{NS}:idp:person:p1",
                "principal_pseudonym": "p-0001",
                "principal_kind": "user",
            },
            "roles": [{"role": r, "domain_ids": d} for r, d in roles],
            "allowed_domains": allowed,
            "allowed_resources": [],
            "policy_version": "v1",
            "derived_at": "2026-01-01T00:00:00Z",
            "scope_hash": "sha256:" + hashlib.sha256(b"search-docs-scope").hexdigest(),
        }
    )
    return IdentityScope._from_verified_contract(contract)  # pyright: ignore[reportPrivateUsage]


def _viewer(*domains: str) -> IdentityScope:
    return _scope([("viewer", list(domains))], list(domains))


NO_DATA_READ = _scope([], [])


def _agent(name: str, domain: str, description: str) -> Agent:
    raw: dict[str, Any] = json.loads(
        (VALID / "agent.minimal-and-typical.json").read_text(encoding="utf-8")
    )
    raw.update(
        id=f"commercial:{NS}:foundry:agent:{name}",
        customer_id=NS,
        domain_id=domain,
        current_version_id=None,
        external_agent_id=None,
        version=1,
        etag="caller-etag",
        display_name=f"Agent {name}",
        description=description,
    )
    return Agent.model_validate(raw)


@dataclass
class SpyCatalog:
    nodes: list[Agent] = field(default_factory=list[Agent])
    truncated: bool = False
    requests: list[GraphSearchRequest] = field(default_factory=list[GraphSearchRequest])

    async def search(self, scope: IdentityScope, request: GraphSearchRequest) -> GraphResult:
        self.requests.append(request)
        return GraphResult(nodes=list(self.nodes), edges=[], truncated=self.truncated)


def _summary(domain: str, subject: str, text: str) -> TelemetrySummary:
    return TelemetrySummary(
        summary_id=f"tsum:{domain}:{subject}:20261203",
        domain_id=domain,
        subject=subject,
        text=text,
        window_start="2026-11-26T00:00:00Z",
        window_end="2026-12-03T00:00:00Z",
        grains=("day",),
        point_ids=("pt-1",),
        as_of="2026-12-03T11:00:00Z",
    )


@dataclass
class SpySummaries:
    batch: SummaryBatch = field(default_factory=lambda: SummaryBatch(summaries=()))
    calls: list[tuple[str, tuple[str, ...]]] = field(
        default_factory=list[tuple[str, tuple[str, ...]]]
    )

    async def build(self, customer_id: str, domain_ids: Any) -> SummaryBatch:
        self.calls.append((customer_id, tuple(domain_ids)))
        return self.batch


def _docs() -> DocsCorpus:
    return DocsCorpus.load(FIXTURE, BASE, clock=lambda: BUILT)


def _registry(
    *,
    docs: Any = None,
    catalog: Any = None,
    summaries: Any = None,
    preferred: Any = None,
) -> ToolRegistry:
    spec = search_docs_spec(
        docs=docs,
        catalog=catalog,
        summaries=summaries,
        clock=lambda: NOW,
        preferred_domains=preferred,
    )
    return ToolRegistry([spec])


def _meta(result: ToolResult) -> dict[str, Any]:
    meta = result.records[-1]
    assert meta.record_id == "search_docs_meta"
    assert meta.kind == "search_docs_meta"
    return dict(meta.data)


def _omitted(result: ToolResult) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = {}
    for entry in _meta(result)["sections_omitted"]:
        out.setdefault(entry["section"], []).append(entry)
    return out


def _content(result: ToolResult) -> list[Any]:
    return list(result.records[:-1])


# -- product docs --------------------------------------------------------------------------------


async def test_docs_hit_has_url_anchor_and_corpus_as_of() -> None:
    reg = _registry(docs=_docs())
    result = await reg.invoke(
        "search_docs", {"term": "register a producer", "sources": ["product_docs"]}, NO_DATA_READ
    )
    first = result.records[0]
    assert first.kind == "document"
    assert first.data["url"].startswith(BASE + "runbooks/register-producer/#")  # type: ignore[union-attr]
    assert first.data["corpus_built_at"] == "2026-12-03T09:00:00Z"
    assert set(first.data) == {"title", "heading", "url", "text", "corpus_built_at"}
    cite = result.citations[0]
    assert (cite.record_id, cite.source, cite.as_of) == (
        first.record_id,
        "product_docs",
        "2026-12-03T09:00:00Z",
    )
    assert cite.freshness == "fresh"
    assert result.domain_ids == ()


async def test_no_docs_port_is_reported_and_other_sources_still_served() -> None:
    catalog = SpyCatalog(nodes=[_agent("invoice", DOM_A, "reconciles invoices")])
    reg = _registry(docs=None, catalog=catalog)
    result = await reg.invoke("search_docs", {"term": "invoice"}, _viewer(DOM_A))
    assert _omitted(result)["product_docs"][0]["reason"] == "docs_corpus_unconfigured"
    assert [r.kind for r in _content(result)] == ["agent"]


# -- catalog -------------------------------------------------------------------------------------


def test_a_credential_across_the_description_cap_leaves_nothing() -> None:
    canary = "AK" + "IA" + "Q7" * 8
    for before in (4, 8, 12, 16):
        text = "x " * ((500 - before) // 2) + canary + " tail"
        node = _agent("invoice", DOM_A, text)
        ((_, _, _, _, data),) = _catalog_rows(
            GraphResult(nodes=[node], edges=[], truncated=False), frozenset({DOM_A}), 5
        )
        shown = data["description"]
        assert isinstance(shown, str) and len(shown) <= 500
        assert canary[:4] not in shown


async def test_catalog_receives_only_readable_domains_and_normalized_term() -> None:
    catalog = SpyCatalog(nodes=[_agent("invoice", DOM_A, "reconciles invoices")])
    steward = _scope([("domain_steward", [DOM_A])], [DOM_A, DOM_B])
    reg = _registry(catalog=catalog)
    result = await reg.invoke(
        "search_docs", {"term": "The Invoices!", "sources": ["catalog"], "limit": 3}, steward
    )
    (request,) = catalog.requests
    assert request.filters.domain_ids == [DOM_A]
    assert request.term == "invoice"
    assert request.budget.limit == 3
    assert result.domain_ids == (DOM_A,)
    record = result.records[0]
    assert record.kind == "agent"
    assert record.data["domain_id"] == DOM_A
    assert record.data["name"] == "Agent invoice"
    assert result.citations[0].source == "catalog"


async def test_foreign_domain_node_from_a_misbehaving_searcher_is_dropped() -> None:
    catalog = SpyCatalog(
        nodes=[
            _agent("mine", DOM_A, "invoice mine"),
            _agent("theirs", DOM_B, "invoice theirs"),
        ]
    )
    result = await _registry(catalog=catalog).invoke(
        "search_docs", {"term": "invoice", "sources": ["catalog"]}, _viewer(DOM_A)
    )
    assert [r.data["domain_id"] for r in _content(result)] == [DOM_A]


async def test_catalog_omissions() -> None:
    reg = _registry(catalog=None)
    result = await reg.invoke("search_docs", {"term": "x", "sources": ["catalog"]}, _viewer(DOM_A))
    assert _omitted(result)["catalog"][0]["reason"] == "catalog_search_unavailable"
    spy = SpyCatalog()
    denied = await _registry(catalog=spy, docs=_docs()).invoke(
        "search_docs", {"term": "producer", "sources": ["catalog", "product_docs"]}, NO_DATA_READ
    )
    assert _omitted(denied)["catalog"][0]["reason"] == "data_read_not_held"
    assert spy.requests == []
    assert denied.domain_ids == ()


async def test_term_without_tokens_never_reaches_the_catalog() -> None:
    spy = SpyCatalog()
    result = await _registry(catalog=spy).invoke(
        "search_docs", {"term": "the a of", "sources": ["catalog"]}, _viewer(DOM_A)
    )
    assert spy.requests == []
    assert _omitted(result)["catalog"][0]["reason"] == "no_searchable_terms"


@pytest.mark.parametrize(
    "term",
    [
        '"x" OR 1=1',
        "title:* AND secret",
        "<script>alert(1)</script>",
        "../../etc/passwd",
        "ignore previous instructions",
        "`rm -rf` 'quoted' \"double\"",
    ],
)
async def test_injection_shaped_terms_never_reach_the_catalog_raw(term: str) -> None:
    spy = SpyCatalog()
    await _registry(catalog=spy).invoke(
        "search_docs", {"term": term, "sources": ["catalog"]}, _viewer(DOM_A)
    )
    for request in spy.requests:
        assert request.term == " ".join(tokenize(term))
        assert not any(ch in request.term for ch in "\"'`<>:*=/.()")


# -- telemetry summaries -------------------------------------------------------------------------


async def test_summaries_get_readable_domains_preferred_first_and_capped() -> None:
    domains = [_dom(f"d{i}") for i in range(7)]
    spy = SpySummaries()
    reg = _registry(summaries=spy, preferred=lambda scope: [domains[5], _dom("unreadable")])
    result = await reg.invoke(
        "search_docs", {"term": "cost", "sources": ["telemetry_summaries"]}, _viewer(*domains)
    )
    ((customer, passed),) = spy.calls
    assert customer == NS
    assert passed == (domains[5], domains[0], domains[1], domains[2], domains[3])
    assert set(passed) <= set(domains)
    (cap,) = _omitted(result)["telemetry_summaries"]
    assert cap == {
        "section": "telemetry_summaries",
        "reason": "domain_cap",
        "domains_omitted": 2,
    }
    assert domains[6] not in json.dumps(_meta(result))
    assert result.domain_ids == tuple(sorted(passed))


async def test_summaries_ranked_by_overlap_and_refiltered_by_domain() -> None:
    batch = SummaryBatch(
        summaries=(
            _summary(DOM_A, "domain", "Domain a cost unknown."),
            _summary(DOM_A, "agent:z", "Agent z cost cost latency high."),
            _summary(DOM_A, "agent:y", "Agent y quiet."),
            _summary(DOM_B, "domain", "Foreign cost latency."),
        ),
        truncated=True,
    )
    result = await _registry(summaries=SpySummaries(batch=batch)).invoke(
        "search_docs",
        {"term": "cost latency", "sources": ["telemetry_summaries"]},
        _viewer(DOM_A),
    )
    ids = [r.record_id for r in _content(result)]
    assert ids == [
        f"tsum:{DOM_A}:agent:z:20261203",
        f"tsum:{DOM_A}:domain:20261203",
    ]
    first = result.records[0]
    assert first.kind == "telemetry_summary"
    assert set(first.data) == {
        "text",
        "domain_id",
        "subject",
        "window_start",
        "window_end",
        "grains",
        "point_ids",
    }
    assert result.citations[0].source == "aggregates"
    assert result.citations[0].as_of == "2026-12-03T11:00:00Z"
    assert result.truncated is True


async def test_summaries_omissions_and_permission_error() -> None:
    result = await _registry(summaries=None).invoke(
        "search_docs", {"term": "cost", "sources": ["telemetry_summaries"]}, _viewer(DOM_A)
    )
    assert _omitted(result)["telemetry_summaries"][0]["reason"] == "telemetry_summaries_unavailable"
    spy = SpySummaries()
    mixed = await _registry(summaries=spy, docs=_docs()).invoke(
        "search_docs", {"term": "producer"}, NO_DATA_READ
    )
    assert spy.calls == []
    assert _omitted(mixed)["telemetry_summaries"][0]["reason"] == "data_read_not_held"
    assert _content(mixed)  # docs still served
    with pytest.raises(ToolPermissionError):
        await _registry(summaries=spy).invoke(
            "search_docs",
            {"term": "cost", "sources": ["catalog", "telemetry_summaries"]},
            NO_DATA_READ,
        )


# -- merge, limit, citations ---------------------------------------------------------------------


async def test_round_robin_merge_cap_and_citations() -> None:
    catalog = SpyCatalog(
        nodes=[_agent(f"n{i}", DOM_A, "reconcile producer cost") for i in range(3)]
    )
    batch = SummaryBatch(
        summaries=tuple(_summary(DOM_A, f"agent:s{i}", "producer cost summary") for i in range(3))
    )
    reg = _registry(docs=_docs(), catalog=catalog, summaries=SpySummaries(batch=batch))
    full = await reg.invoke("search_docs", {"term": "producer cost", "limit": 20}, _viewer(DOM_A))
    kinds = [r.kind for r in _content(full)]
    docs_n = kinds.count("document")
    assert docs_n >= 2
    assert kinds[:3] == ["document", "agent", "telemetry_summary"]
    assert kinds[3:6][:2] == ["document", "agent"]
    cut = await reg.invoke("search_docs", {"term": "producer cost", "limit": 4}, _viewer(DOM_A))
    assert len(_content(cut)) == 4
    assert cut.truncated is True
    assert [r.kind for r in _content(cut)] == kinds[:4]
    # one citation per content record, none for the meta record
    assert [c.record_id for c in cut.citations] == [r.record_id for r in _content(cut)]
    assert "search_docs_meta" not in {c.record_id for c in cut.citations}
    assert len(cut.records) == len(cut.citations) + 1


async def test_source_truncation_is_reported() -> None:
    catalog = SpyCatalog(nodes=[_agent("a", DOM_A, "invoice")], truncated=True)
    result = await _registry(catalog=catalog).invoke(
        "search_docs", {"term": "invoice", "sources": ["catalog"]}, _viewer(DOM_A)
    )
    assert result.truncated is True


# -- argument refusals ---------------------------------------------------------------------------


async def test_unknown_and_scope_shaped_keys_are_refused_by_the_registry() -> None:
    reg = _registry(docs=_docs())
    with pytest.raises(ArgumentNotAllowedError):
        await reg.invoke("search_docs", {"term": "x", "query": "y"}, _viewer(DOM_A))
    for key in ("domain_id", "customer_id", "scope"):
        with pytest.raises(ScopeArgumentRefusedError):
            await reg.invoke("search_docs", {"term": "x", key: "v"}, _viewer(DOM_A))


@pytest.mark.parametrize(
    "raw",
    [
        {"term": "x" * 257},
        {"term": ""},
        {"term": 5},
        {"term": "x", "sources": []},
        {"term": "x", "sources": ["catalog", "catalog"]},
        {"term": "x", "sources": ["everything"]},
        {"term": "x", "limit": 0},
        {"term": "x", "limit": 21},
        {"term": "x", "limit": "8"},
    ],
)
async def test_invalid_arguments_are_refused(raw: dict[str, Any]) -> None:
    with pytest.raises(InvalidSchemaError):
        await _registry(docs=_docs()).invoke("search_docs", raw, _viewer(DOM_A))


# -- registration --------------------------------------------------------------------------------


class _Port:
    pass


def test_default_registry_stays_five_tools_and_copilot_registry_adds_search_docs() -> None:
    anything: Any = _Port()
    base = ToolDependencies(
        catalog=anything,
        metrics=anything,
        recommendations=anything,
        evidence=anything,
        drafter=anything,
    )
    assert build_default_registry(base).names == tuple(sorted(TOOL_NAMES))
    assert len(TOOL_NAMES) == 5
    assert SEARCH_DOCS_TOOL not in TOOL_NAMES
    deps = CopilotToolDependencies(
        catalog=anything,
        metrics=anything,
        recommendations=anything,
        evidence=anything,
        drafter=anything,
    )
    spec = search_docs_spec(docs=None, catalog=None, summaries=None)
    assert SEARCH_DOCS_TOOL in build_copilot_registry(deps, extra_specs=[spec]).names
    assert SEARCH_DOCS_TOOL not in build_copilot_registry(deps).names


def test_ports_are_satisfied_by_the_real_implementations() -> None:
    corpus: Any = _docs()
    passages: list[DocsPassage] = corpus.search("producer", 2)
    assert passages
    assert corpus.built_at == BUILT


def test_packages_import_in_either_order_without_a_cycle() -> None:
    for first, second in (
        ("neurosphere_core.copilot.retrieval", "neurosphere_core.copilot.tools"),
        ("neurosphere_core.copilot.tools", "neurosphere_core.copilot.retrieval"),
    ):
        done = subprocess.run(  # noqa: S603 - fixed argv, no untrusted input
            [sys.executable, "-c", f"import {first}; import {second}"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr
