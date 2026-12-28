"""``search_docs``: grounded search over product docs, the catalog and telemetry summaries.

Three sources, each reached through a narrow port declared here and each scoped by the
server-derived ``IdentityScope`` (never by an argument):

* ``product_docs``: the published docs corpus. Product-public, so it needs no domain permission.
* ``catalog``: entities in the caller's ``data.read`` domains. The term handed to the catalog
  searcher is ONLY the normalized tokens of the model text (``tokenize``), never the raw string,
  and every returned node is checked against the readable domains a second time.
* ``telemetry_summaries``: plain-text per-domain summaries for the ``data.read`` domains, the
  copilot's context domains first, at most ``MAX_SUMMARY_DOMAINS`` domains per call. Domains past
  the cap are reported as a count, never by id.

Order of work is scope, then rank, then cap. Sources are merged round-robin (docs, catalog,
summaries, each in its own rank order) and cut at ``limit``.

A source that cannot run is reported in the ``search_docs_meta`` record (``sections_omitted`` with
a reason code) and the other sources are still served; only a caller with no ``data.read``
anywhere who asked for no product docs is denied. The meta record has NO citation: a citation must
point at a real source record and the meta record is not one. Every other record carries exactly
one citation built from the same row.

Not part of ``build_default_registry`` (MCP and reports consume that). The copilot registers it
through ``build_copilot_registry(..., extra_specs=[search_docs_spec(...)])``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, Protocol

from neurosphere_contracts.query.v1.budget import Budget
from pydantic import Field, JsonValue, StrictInt, StrictStr, field_validator

from neurosphere_core.auth.scope import Permission, domains_with_permission
from neurosphere_core.catalog import EntityFilter
from neurosphere_core.catalog.protocol import GraphResult, GraphSearchRequest
from neurosphere_core.copilot.models.redaction import redact_text
from neurosphere_core.copilot.retrieval.docs import DocsPassage, tokenize
from neurosphere_core.copilot.retrieval.hybrid import RankedDocsSearcher, RankedPassages
from neurosphere_core.copilot.tools.args import ToolArgs
from neurosphere_core.copilot.tools.errors import ToolPermissionError
from neurosphere_core.copilot.tools.models import Citation, FreshnessPolicy, ToolRecord, ToolResult
from neurosphere_core.copilot.tools.registry import ToolSpec
from neurosphere_core.scope import IdentityScope

if TYPE_CHECKING:
    # ``retrieval.summaries`` imports ``copilot.tools.ports`` (hence this package), so it is
    # imported lazily at run time to keep either package importable first.
    from neurosphere_core.copilot.retrieval.summaries import SummaryBatch

__all__ = [
    "MAX_CATALOG_DOMAINS",
    "META_RECORD_ID",
    "SEARCH_SOURCES",
    "TOOL_NAME",
    "CatalogSearcher",
    "DocsSearcher",
    "SearchDocsArgs",
    "SummarySource",
    "search_docs_spec",
]

TOOL_NAME: Final = "search_docs"
META_RECORD_ID: Final = "search_docs_meta"
MAX_CATALOG_DOMAINS: Final = 100  # ``EntityFilter.domain_ids`` ceiling
_CATALOG_TIMEOUT_MS: Final = 3_000
_MAX_DESCRIPTION_CHARS: Final = 500
_MAX_LIST_ITEMS: Final = 20

Source = Literal["product_docs", "catalog", "telemetry_summaries"]
SEARCH_SOURCES: Final[tuple[Source, ...]] = ("product_docs", "catalog", "telemetry_summaries")

# (record_id, kind, source, as_of, data): the raw material of one record and its citation.
_Row = tuple[str, str, str, str | None, dict[str, JsonValue]]


class DocsSearcher(Protocol):
    """The docs corpus (``DocsCorpus`` satisfies it)."""

    built_at: datetime

    def search(self, term: str, limit: int) -> list[DocsPassage]: ...


class CatalogSearcher(Protocol):
    """Bounded catalog search (``GraphQuery.search`` satisfies it)."""

    async def search(self, scope: IdentityScope, request: GraphSearchRequest) -> GraphResult: ...


class SummarySource(Protocol):
    """Telemetry summaries for domains the caller already holds (``TelemetrySummaryBuilder``)."""

    async def build(self, customer_id: str, domain_ids: Sequence[str]) -> SummaryBatch: ...


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _all_sources() -> list[Source]:
    return list(SEARCH_SOURCES)


class SearchDocsArgs(ToolArgs):
    """A term, the sources to search and a limit. No scope, domain or customer field exists."""

    term: Annotated[StrictStr, Field(min_length=1, max_length=256)]
    sources: list[Source] = Field(default_factory=_all_sources)
    limit: Annotated[StrictInt, Field(ge=1, le=20)] = 8

    @field_validator("sources")
    @classmethod
    def _unique_sources(cls, value: list[Source]) -> list[Source]:
        if not 1 <= len(value) <= len(SEARCH_SOURCES) or len(set(value)) != len(value):
            raise ValueError("sources must be 1 to 3 unique values")
        return value


def _entity_domain(dump: dict[str, Any]) -> str | None:
    domain = dump.get("domain_id")
    if isinstance(domain, str):
        return domain
    if dump.get("entity_type") == "domain" and isinstance(dump.get("id"), str):
        return str(dump["id"])
    return None


def _bounded_list(value: object) -> list[JsonValue]:
    return list(value)[:_MAX_LIST_ITEMS] if isinstance(value, list) else []


def _catalog_rows(result: GraphResult, readable: frozenset[str], limit: int) -> list[_Row]:
    rows: list[_Row] = []
    for node in result.nodes:
        dump: dict[str, Any] = node.model_dump(mode="json")
        domain = _entity_domain(dump)
        if domain is None or domain not in readable:
            continue
        description = dump.get("description")
        data: dict[str, JsonValue] = {
            "id": dump["id"],
            "name": dump.get("display_name") or dump.get("name"),
            "entity_type": dump["entity_type"],
            "domain_id": domain,
            "description": (
                # Redact, then cap: a cut credential would no longer be recognised.
                redact_text(description)[:_MAX_DESCRIPTION_CHARS]
                if isinstance(description, str)
                else None
            ),
            "tags": _bounded_list(dump.get("tags")),
            "capabilities": _bounded_list(dump.get("capabilities")),
        }
        updated = dump.get("updated_at")
        rows.append(
            (
                str(dump["id"]),
                str(dump["entity_type"]),
                "catalog",
                updated if isinstance(updated, str) else None,
                data,
            )
        )
        if len(rows) >= limit:
            break
    return rows


def _summary_rows(batch: SummaryBatch, readable: frozenset[str], tokens: set[str]) -> list[_Row]:
    ranked: list[tuple[int, str, _Row]] = []
    for summary in batch.summaries:
        if summary.domain_id not in readable:
            continue
        overlap = len(tokens & set(tokenize(summary.text)))
        if overlap == 0:
            continue
        data: dict[str, JsonValue] = {
            "text": summary.text,
            "domain_id": summary.domain_id,
            "subject": summary.subject,
            "window_start": summary.window_start,
            "window_end": summary.window_end,
            "grains": list(summary.grains),
            "point_ids": list(summary.point_ids),
        }
        row: _Row = (summary.summary_id, "telemetry_summary", "aggregates", summary.as_of, data)
        ranked.append((overlap, summary.summary_id, row))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [row for _, _, row in ranked]


def _doc_rows(
    passages: Sequence[DocsPassage],
    built_at: datetime,
    ranked: RankedPassages | None = None,
) -> list[_Row]:
    as_of = _iso(built_at)
    rows: list[_Row] = []
    for p in passages:
        data: dict[str, JsonValue] = {
            "title": p.title,
            "heading": p.heading,
            "url": p.url,
            "text": p.text,
            "corpus_built_at": as_of,
        }
        if ranked is not None:  # only a hybrid-capable searcher adds these keys (PRP-135)
            data["ranking"] = ranked.ranking
            data["signals_used"] = list(ranked.signals_used)
        rows.append((p.passage_id, "document", "product_docs", as_of, data))
    return rows


def _round_robin(lists: Sequence[list[_Row]], limit: int) -> tuple[list[_Row], bool]:
    """Interleave the ranked lists (list order, then rank order); cut at ``limit``."""
    merged: list[_Row] = []
    depth = max((len(items) for items in lists), default=0)
    total = sum(len(items) for items in lists)
    for rank in range(depth):
        for items in lists:
            if rank < len(items):
                merged.append(items[rank])
    return merged[:limit], total > limit


def _order_domains(
    scope: IdentityScope,
    readable: tuple[str, ...],
    preferred: Callable[[IdentityScope], Sequence[str]] | None,
) -> list[str]:
    """Readable domains, the context ones first. ``preferred`` only reorders, never adds."""
    wanted = set(preferred(scope)) if preferred is not None else set()
    return [d for d in readable if d in wanted] + [d for d in readable if d not in wanted]


def search_docs_spec(
    *,
    docs: DocsSearcher | None,
    catalog: CatalogSearcher | None,
    summaries: SummarySource | None,
    clock: Callable[[], datetime] = _utc_now,
    freshness: FreshnessPolicy = FreshnessPolicy(),  # noqa: B008 - frozen, shared by design
    preferred_domains: Callable[[IdentityScope], Sequence[str]] | None = None,
) -> ToolSpec:
    """Build the ``search_docs`` spec. Permission: ``data.read`` (docs need none)."""

    async def run(scope: IdentityScope, args: SearchDocsArgs) -> ToolResult:
        from neurosphere_core.copilot.retrieval.summaries import MAX_SUMMARY_DOMAINS

        now = clock()
        wanted = set(args.sources)
        readable = tuple(sorted(domains_with_permission(scope, Permission.DATA_READ, now=now)))
        if not readable and "product_docs" not in wanted:
            raise ToolPermissionError(Permission.DATA_READ.value)
        readable_set = frozenset(readable)
        tokens = tokenize(args.term)
        consulted: set[str] = set()
        omitted: list[JsonValue] = []
        included: list[JsonValue] = []
        truncated = False
        per_source: list[list[_Row]] = []
        docs_ranking: dict[str, JsonValue] | None = None

        if "product_docs" in wanted:
            if docs is None:
                omitted.append({"section": "product_docs", "reason": "docs_corpus_unconfigured"})
            else:
                included.append("product_docs")
                if isinstance(docs, RankedDocsSearcher):
                    ranked = await docs.search_ranked(args.term, args.limit)
                    per_source.append(_doc_rows(ranked.passages, docs.built_at, ranked))
                    docs_ranking = {
                        "ranking": ranked.ranking,
                        "signals_used": list(ranked.signals_used),
                        "fallback_reason": ranked.fallback_reason,
                        "passages_not_embedded": ranked.passages_not_embedded,
                    }
                else:
                    per_source.append(_doc_rows(docs.search(args.term, args.limit), docs.built_at))

        if "catalog" in wanted:
            if not readable:
                omitted.append({"section": "catalog", "reason": "data_read_not_held"})
            elif catalog is None:
                omitted.append({"section": "catalog", "reason": "catalog_search_unavailable"})
            elif not tokens:
                omitted.append({"section": "catalog", "reason": "no_searchable_terms"})
            else:
                domains = list(readable[:MAX_CATALOG_DOMAINS])
                if len(readable) > len(domains):
                    omitted.append(
                        {
                            "section": "catalog",
                            "reason": "domain_cap",
                            "domains_omitted": len(readable) - len(domains),
                        }
                    )
                consulted.update(domains)
                included.append("catalog")
                request = GraphSearchRequest(
                    term=" ".join(tokens),
                    filters=EntityFilter(domain_ids=domains),
                    budget=Budget(
                        timeout_ms=_CATALOG_TIMEOUT_MS,
                        limit=args.limit,
                        max_depth=0,
                        max_nodes=args.limit,
                    ),
                )
                found = await catalog.search(scope, request)
                truncated = truncated or found.truncated
                per_source.append(_catalog_rows(found, readable_set, args.limit))

        if "telemetry_summaries" in wanted:
            if not readable:
                omitted.append({"section": "telemetry_summaries", "reason": "data_read_not_held"})
            elif summaries is None:
                omitted.append(
                    {"section": "telemetry_summaries", "reason": "telemetry_summaries_unavailable"}
                )
            else:
                ordered = _order_domains(scope, readable, preferred_domains)
                chosen = ordered[:MAX_SUMMARY_DOMAINS]
                if len(ordered) > len(chosen):
                    omitted.append(
                        {
                            "section": "telemetry_summaries",
                            "reason": "domain_cap",
                            "domains_omitted": len(ordered) - len(chosen),
                        }
                    )
                consulted.update(chosen)
                included.append("telemetry_summaries")
                batch = await summaries.build(scope.customer_id, chosen)
                truncated = truncated or batch.truncated
                per_source.append(_summary_rows(batch, readable_set, set(tokens)))

        merged, cut = _round_robin(per_source, args.limit)
        truncated = truncated or cut

        records: list[ToolRecord] = []
        citations: list[Citation] = []
        for record_id, kind, source, as_of, data in merged:
            records.append(ToolRecord(record_id=record_id, kind=kind, data=data))
            citations.append(
                Citation(
                    record_id=record_id,
                    kind=kind,
                    source=source,
                    as_of=as_of,
                    freshness=freshness.of_row(kind, source, as_of, now),
                )
            )
        meta: dict[str, JsonValue] = {
            "sources_included": included,
            "sections_omitted": omitted,
        }
        if docs_ranking is not None:
            meta["docs_ranking"] = docs_ranking
        records.append(ToolRecord(record_id=META_RECORD_ID, kind="search_docs_meta", data=meta))
        return ToolResult(
            tool=TOOL_NAME,
            records=tuple(records),
            citations=tuple(citations),
            truncated=truncated,
            domain_ids=tuple(sorted(consulted)),
        )

    return ToolSpec(
        TOOL_NAME,
        "Search the published product docs, catalog entities and telemetry summaries.",
        SearchDocsArgs,
        Permission.DATA_READ,
        run,
    )
