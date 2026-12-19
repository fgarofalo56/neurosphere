"""The documented read signals (docs/connectors/verification/purview.md).

* Discovery query (asset search): ``id``, ``qualifiedName``, ``classification[]``, ``label[]``.
* Lineage by GUID: ``relations`` of ``fromEntityId`` and ``toEntityId``.

Everything else in a response is dropped here, before anything leaves the connector. A
sensitivity label field was not found in the documentation, so none is read.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.parse import quote

import httpx
from neurosphere_connector.vault import SecretValue

from neurosphere_connector_purview.client import Budget, get_json, post_json
from neurosphere_connector_purview.hosts import API_VERSION

__all__ = [
    "LINEAGE_DEPTH",
    "MAX_LINEAGE_ASSETS",
    "MAX_PAGES_PER_SCOPE",
    "PAGE_LIMIT",
    "RawAsset",
    "SearchOutcome",
    "collapse_lineage",
    "read_lineage",
    "search_assets",
]

PAGE_LIMIT: Final = 1000
MAX_PAGES_PER_SCOPE: Final = 5
LINEAGE_DEPTH: Final = 3
MAX_LINEAGE_ASSETS: Final = 200
_MAX_HOPS: Final = 6
_MAX_NAME: Final = 256


@dataclass(frozen=True, slots=True)
class RawAsset:
    guid: str
    qualified_name: str
    classifications: tuple[str, ...]
    labels: tuple[str, ...]


@dataclass(slots=True)
class SearchOutcome:
    assets: list[RawAsset] = field(default_factory=list)
    complete: bool = True
    reason: str | None = None


def _names(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    seen = dict.fromkeys(v for v in value if isinstance(v, str) and 0 < len(v) <= _MAX_NAME)
    return tuple(seen)


def _asset(raw: object) -> RawAsset | None:
    if not isinstance(raw, Mapping):
        return None
    guid, qualified = raw.get("id"), raw.get("qualifiedName")
    if not isinstance(guid, str) or not isinstance(qualified, str):
        return None
    return RawAsset(guid, qualified, _names(raw.get("classification")), _names(raw.get("label")))


async def search_assets(
    http: httpx.AsyncClient,
    host: str,
    collections: Sequence[str],
    token: SecretValue,
    budget: Budget,
) -> SearchOutcome:
    """Every asset of the collections (or of the whole account when none is named), paged.

    A page cap or a failed page makes the outcome incomplete; assets already read are kept.
    """
    out = SearchOutcome()
    url = f"https://{host}/datamap/api/search/query?api-version={API_VERSION}"
    scopes: list[str | None] = list(collections) or [None]
    for collection in scopes:
        continuation: str | None = None
        for _ in range(MAX_PAGES_PER_SCOPE):
            payload: dict[str, Any] = {"keywords": None, "limit": PAGE_LIMIT}
            if collection is not None:
                payload["filter"] = {"collectionId": collection}
            if continuation is not None:
                payload["continuationToken"] = continuation
            body, reason = await post_json(http, url, payload, token, budget)
            if body is None:
                out.complete, out.reason = False, out.reason or reason
                break
            values = body.get("value")
            if not isinstance(values, list):
                out.complete, out.reason = False, out.reason or "purview_vendor_error"
                break
            out.assets.extend(a for a in map(_asset, values) if a is not None)
            token_next = body.get("continuationToken")
            if not isinstance(token_next, str) or not token_next:
                break
            continuation = token_next
        else:
            out.complete = False  # page cap reached with more data
    return out


async def read_lineage(
    http: httpx.AsyncClient,
    host: str,
    guids: Iterable[str],
    token: SecretValue,
    budget: Budget,
) -> tuple[list[tuple[str, str]], bool, str | None]:
    """``(from_guid, to_guid)`` relations around each GUID, whether every read succeeded, and the
    first failure reason. Capped at ``MAX_LINEAGE_ASSETS`` GUIDs (the cap makes it incomplete)."""
    wanted = list(dict.fromkeys(guids))
    complete = len(wanted) <= MAX_LINEAGE_ASSETS
    pairs: dict[tuple[str, str], None] = {}
    reason: str | None = None
    for guid in wanted[:MAX_LINEAGE_ASSETS]:
        url = (
            f"https://{host}/datamap/api/atlas/v2/lineage/{quote(guid, safe='')}"
            f"?direction=BOTH&depth={LINEAGE_DEPTH}"
        )
        body, failure = await get_json(http, url, token, budget)
        if body is None:
            complete, reason = False, reason or failure
            continue
        relations = body.get("relations")
        if not isinstance(relations, list):
            complete, reason = False, reason or "purview_vendor_error"
            continue
        for rel in relations:
            if isinstance(rel, Mapping):
                a, b = rel.get("fromEntityId"), rel.get("toEntityId")
                if isinstance(a, str) and isinstance(b, str):
                    pairs[(a, b)] = None
    return list(pairs), complete, reason


def collapse_lineage(
    pairs: Iterable[tuple[str, str]], matched: Mapping[str, str]
) -> list[tuple[str, str]]:
    """Dataset to dataset flows between MATCHED assets (``guid -> ref``): a path through
    unmatched nodes (processes, unknown assets) counts as one flow. Bounded by ``_MAX_HOPS``."""
    forward: dict[str, list[str]] = defaultdict(list)
    for a, b in pairs:
        forward[a].append(b)
    flows: dict[tuple[str, str], None] = {}
    for start, start_ref in matched.items():
        queue: deque[tuple[str, int]] = deque([(start, 0)])
        seen = {start}
        while queue:
            node, hops = queue.popleft()
            if hops >= _MAX_HOPS:
                continue
            for nxt in forward.get(node, ()):
                if nxt in seen:
                    continue
                seen.add(nxt)
                if nxt in matched:
                    if matched[nxt] != start_ref:
                        flows[(start_ref, matched[nxt])] = None
                else:
                    queue.append((nxt, hops + 1))
    return list(flows)
