"""PRP-80 item 4: ``search_docs`` wiring, settings and citation links. Offline."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from copilot_api_harness import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    NOW,
    ScriptedAdapter,
    call,
    make_scope,
    make_world,
    run_turn,
    say,
)
from copilot_http_harness import (  # pyright: ignore[reportMissingImports]
    COPILOT_PREFIX,
    make_http,
    parse_sse,
)
from fastapi.testclient import TestClient
from neurosphere_api import main
from neurosphere_api.copilot import (
    ActionPlaneDrafter,
    CopilotEngine,
    CopilotSettings,
    configure_copilot,
)
from neurosphere_api.copilot.models import CitationEvent, CitationView
from neurosphere_api.copilot.retrieval_settings import (
    DEFAULT_DOCS_BASE_URL,
    CopilotRetrievalSettings,
)
from neurosphere_api.copilot.tooling import CopilotExtraPorts, build_tool_ports
from neurosphere_contracts.catalog.v1.agent import Agent  # noqa: F401  (import-path parity)
from neurosphere_core.catalog.protocol import GraphResult, GraphSearchRequest
from neurosphere_core.copilot.models import redact_request
from neurosphere_core.copilot.retrieval.docs import DocsCorpus
from neurosphere_core.copilot.retrieval.summaries import SummaryBatch, TelemetrySummary
from neurosphere_core.copilot.tools import ToolDependencies, build_default_registry
from neurosphere_core.scope import IdentityScope

SITE = (
    Path(__file__).resolve().parents[4]
    / "packages"
    / "core"
    / "tests"
    / "copilot_retrieval"
    / "fixtures"
    / "docs_site"
)
BASE = "https://docs.example.test/neurosphere/"
SEARCH_DOCS = {"term": "register a producer", "sources": ["product_docs"]}


def analyst() -> IdentityScope:
    return make_scope([("analyst", [FINANCE])], [FINANCE])


class _Catalog:
    async def search(self, scope: IdentityScope, request: GraphSearchRequest) -> GraphResult:
        return GraphResult(nodes=[], edges=[], truncated=False)


@dataclass
class _Summaries:
    batch: SummaryBatch = field(default_factory=lambda: SummaryBatch(summaries=()))

    async def build(self, customer_id: str, domain_ids: Any) -> SummaryBatch:
        return self.batch


def _ctx(env: Mapping[str, str], **state: object) -> Any:
    shared: dict[str, object] = {}
    return SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(**state)),
        environ=env,
        maybe_shared=lambda key: shared.get(key.name),
    )


def _engine(model: ScriptedAdapter, extra: CopilotExtraPorts) -> CopilotEngine:
    return CopilotEngine(
        adapter=model,
        ports=make_world().ports,
        settings=CopilotSettings(),
        clock=lambda: NOW,
        extra_ports=extra,
    )


def _docs_ports() -> CopilotExtraPorts:
    return CopilotExtraPorts(docs=DocsCorpus.load(SITE, BASE), docs_base_url=BASE)


def _tool_content(model: ScriptedAdapter) -> str:
    return "\n".join(t.content for t in model.requests[-1].turns if t.role == "tool")


# -- settings -----------------------------------------------------------------------------------


def test_settings_defaults_blank_and_overlay_order() -> None:
    assert CopilotRetrievalSettings.from_environs([{}]) == CopilotRetrievalSettings()
    blank = CopilotRetrievalSettings.from_environs(
        [{"NS_COPILOT_DOCS_DIR": "  ", "NS_COPILOT_DOCS_BASE_URL": ""}]
    )
    assert blank.docs_dir is None and blank.docs_base_url == DEFAULT_DOCS_BASE_URL
    merged = CopilotRetrievalSettings.from_environs(
        [{"NS_COPILOT_DOCS_DIR": "/a"}, {"NS_COPILOT_DOCS_DIR": "/b"}]
    )
    assert merged.docs_dir == "/b"


@pytest.mark.parametrize(
    "value",
    [
        "http://docs.example.test/",
        "javascript:alert(1)",
        "ftp://docs.example.test/",
        "https://user:pw@docs.example.test/",
        "https:///nohost",
        "https://docs.example.test/?q=1",
    ],
)
def test_unacceptable_base_url_falls_back_with_a_reason(
    value: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        settings = CopilotRetrievalSettings.from_environs([{"NS_COPILOT_DOCS_BASE_URL": value}])
    assert settings.docs_base_url == DEFAULT_DOCS_BASE_URL
    assert any(getattr(r, "reason", None) == "docs_base_url_invalid" for r in caplog.records)


def test_https_and_local_http_base_urls_are_accepted() -> None:
    for value in (BASE, "http://localhost:8000/", "http://127.0.0.1/docs/"):
        got = CopilotRetrievalSettings.from_environs([{"NS_COPILOT_DOCS_BASE_URL": value}])
        assert got.docs_base_url == value


# -- build_tool_ports -----------------------------------------------------------------------------


def test_ports_load_the_corpus_once_from_the_env() -> None:
    ports = build_tool_ports(
        _ctx({"NS_COPILOT_DOCS_DIR": str(SITE), "NS_COPILOT_DOCS_BASE_URL": BASE})
    )
    assert ports.docs is not None and ports.docs_base_url == BASE
    assert ports.docs.search("register a producer", 3)
    assert ports.catalog_search is None and ports.summaries is None


def test_ports_without_the_dir_log_unconfigured_and_bind_the_rest(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO):
        ports = build_tool_ports(_ctx({}, catalog_graph=_Catalog()))
    assert ports.docs is None and ports.catalog_search is not None
    assert any(getattr(r, "reason", None) == "docs_corpus_unconfigured" for r in caplog.records)


def test_a_bad_dir_is_a_logged_reason_never_a_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    missing = tmp_path / "nope"
    with caplog.at_level(logging.INFO):
        ports = build_tool_ports(_ctx({"NS_COPILOT_DOCS_DIR": str(missing)}))
    assert ports.docs is None
    reasons = [getattr(r, "reason", None) for r in caplog.records]
    assert "docs_corpus_missing" in reasons
    assert all(str(missing) not in r.getMessage() for r in caplog.records)


def test_readyz_is_unchanged_by_the_docs_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_ENV", "local")
    monkeypatch.delenv("NS_COPILOT_DOCS_DIR", raising=False)
    before = TestClient(main.create()).get("/readyz").status_code
    monkeypatch.setenv("NS_COPILOT_DOCS_DIR", str(SITE / "does-not-exist"))
    after = TestClient(main.create()).get("/readyz").status_code
    assert before == after


# -- the tool in a turn ---------------------------------------------------------------------------


async def test_a_docs_citation_carries_a_url_under_the_base_and_the_corpus_build_time() -> None:
    model = ScriptedAdapter(call("search_docs", SEARCH_DOCS), say("Open Producers [cite:r1]."))
    turn = await run_turn(_engine(model, _docs_ports()), analyst())
    assert turn.terminal.name == "done"
    (event,) = turn.of("citation")
    payload = event.payload
    assert isinstance(payload, CitationEvent)
    assert payload.kind == "document" and payload.source == "product_docs"
    assert payload.url is not None and payload.url.startswith(BASE)
    assert payload.as_of is not None and payload.as_of.endswith("Z")
    assert payload.window_start is None and payload.window_end is None
    wire = event.encode().decode()
    assert '"url":"' + BASE in wire and "window_start" not in wire
    assert turn.persisted[0].citations[0].url == payload.url


async def test_the_model_sees_a_long_docs_url_whole(tmp_path: Path) -> None:
    """Issue 483: the opaque-run rule used to turn the path and the anchor into a marker."""
    slug = "register-a-producer-with-the-ingestion-edge-of-your-deployment"
    page = tmp_path / "runbooks" / slug / "index.html"
    page.parent.mkdir(parents=True)
    page.write_text(
        f'<article><h1 id="{slug}">Register a producer</h1><p>Open Producers.</p></article>',
        encoding="utf-8",
    )
    docs = CopilotExtraPorts(docs=DocsCorpus.load(tmp_path, BASE), docs_base_url=BASE)
    model = ScriptedAdapter(call("search_docs", SEARCH_DOCS), say("Open Producers [cite:r1]."))
    await run_turn(_engine(model, docs), analyst())
    url = f"{BASE}runbooks/{slug}/#{slug}"
    assert f'"{url}"' in _tool_content(model)
    # The adapter redacts the request again before it sends it.
    sent = redact_request(model.requests[-1])
    assert any(f'"{url}"' in t.content for t in sent.turns if t.role == "tool")


async def test_a_url_outside_the_base_is_dropped() -> None:
    other = CopilotExtraPorts(docs=DocsCorpus.load(SITE, BASE), docs_base_url="https://x.test/")
    model = ScriptedAdapter(call("search_docs", SEARCH_DOCS), say("Open Producers [cite:r1]."))
    turn = await run_turn(_engine(model, other), analyst())
    (event,) = turn.of("citation")
    assert isinstance(event.payload, CitationEvent) and event.payload.url is None
    assert "url" not in event.encode().decode()


async def test_without_a_corpus_the_tool_is_registered_and_reports_it() -> None:
    extra = CopilotExtraPorts(catalog_search=_Catalog(), docs_base_url=BASE)
    model = ScriptedAdapter(call("search_docs", SEARCH_DOCS), say("Nothing [cite:r1]."))
    turn = await run_turn(_engine(model, extra), analyst())
    assert "docs_corpus_unconfigured" in _tool_content(model)
    assert not turn.of("citation")
    assert [r.name for r in model.requests[0].tools if r.name == "search_docs"]


async def test_the_tool_is_absent_when_no_retrieval_port_is_bound() -> None:
    model = ScriptedAdapter(say("Hello."))
    await run_turn(_engine(model, CopilotExtraPorts()), analyst())
    assert "search_docs" not in [t.name for t in model.requests[0].tools]


async def test_a_telemetry_summary_citation_carries_its_window() -> None:
    summary = TelemetrySummary(
        summary_id=f"tsum:{FINANCE}:domain:20261021",
        domain_id=FINANCE,
        subject="domain",
        text="Finance cost summary for the week.",
        window_start="2026-10-14T00:00:00Z",
        window_end="2026-10-21T00:00:00Z",
        grains=("day",),
        point_ids=("pt-1",),
        as_of="2026-10-21T11:00:00Z",
    )
    extra = CopilotExtraPorts(
        catalog_search=_Catalog(),
        summaries=_Summaries(SummaryBatch(summaries=(summary,))),
        docs_base_url=BASE,
    )
    args = {"term": "finance cost", "sources": ["telemetry_summaries"]}
    model = ScriptedAdapter(call("search_docs", args), say("Cost was steady [cite:r1]."))
    turn = await run_turn(_engine(model, extra), analyst())
    (event,) = turn.of("citation")
    payload = event.payload
    assert isinstance(payload, CitationEvent) and payload.kind == "telemetry_summary"
    assert (payload.window_start, payload.window_end) == (
        "2026-10-14T00:00:00Z",
        "2026-10-21T00:00:00Z",
    )
    assert payload.url is None and "url" not in event.encode().decode()


def test_existing_citation_wire_shape_is_unchanged_when_links_are_absent() -> None:
    view = CitationView(
        record_id="r", kind="agent", source="catalog", as_of=None, freshness="fresh"
    )
    assert set(view.stored()) == {"record_id", "kind", "source", "as_of", "freshness"}


# -- over HTTP: the stored turn keeps the url ----------------------------------------------------


def test_the_stored_turn_keeps_the_url() -> None:
    from action_plane_harness import ALICE  # pyright: ignore[reportMissingImports]

    model = ScriptedAdapter(call("search_docs", SEARCH_DOCS), say("Open Producers [cite:r1]."))
    http = make_http(model, configured=False)
    app = http.api.h.app
    world = http.world
    configure_copilot(
        app,
        model_adapter=model,
        conversation_store=http.store,
        evidence_reader=world.evidence,
        extra_ports=_docs_ports(),
    )
    app.state.catalog_repository = world.catalog
    app.state.aggregate_reader = world.metrics
    app.state.recommendation_store = world.recs
    created = http.create(ALICE).json()["id"]
    response = http.send(ALICE, created)
    assert response.status_code == 200, response.text
    events = parse_sse(response.text)
    assert [n for n, _ in events][-1] == "done", events
    citation = next(d for n, d in events if n == "citation")
    assert citation["kind"] == "document" and citation["url"].startswith(BASE)

    view = http.client.get(f"{COPILOT_PREFIX}/conversations/{created}", headers=http.headers(ALICE))
    assert view.status_code == 200
    stored = [c for t in view.json()["turns"] for c in t["citations"]]
    assert stored and all(c["url"].startswith(BASE) for c in stored)
    _ = cast(Any, stored)


# -- copilot only ---------------------------------------------------------------------------------


def test_the_default_registry_used_by_mcp_and_reports_excludes_search_docs() -> None:
    world = make_world()
    registry = build_default_registry(
        ToolDependencies(
            catalog=world.catalog,
            metrics=world.metrics,
            recommendations=world.recs,
            evidence=world.evidence,
            drafter=ActionPlaneDrafter(None, "corr-test"),
        )
    )
    assert "search_docs" not in registry.names
