"""The Purview label connector (PRP-120 item 3). Thin, read-only, retiring.

Per run: ask the label projection (``extras["label_targets"]``) which asset references are in
scope, read the account's assets (search) and, with ``read_lineage``, the lineage around matched
assets, and hand ONE ``LabelRun`` to the projection (``extras["label_sink"]``). The connector holds
no store client, never creates an entity and writes nothing to Purview.

* Matching is by normalised ``qualifiedName`` against the targets, exact only. Unmatched assets
  are counted, never carried.
* Classification names become ``classification`` labels and Data Map asset labels become ``tag``
  labels. No ``sensitivity_label`` is produced: its field was not found (verification file).
* A run that did not read everything (page cap, failed page, rate limit) says so
  (``labels_complete`` false), so the projection removes nothing.

Credentials: a managed identity only (``ctx.tokens``). A token is a ``SecretValue``; nothing here
logs, stores or raises a token, header or body.
"""

from __future__ import annotations

from typing import Any, Final, Literal

from neurosphere_connector import EstateConnector, RunContext, RunResult, TokenRefusedError
from neurosphere_connector.health import CoverageReport
from neurosphere_contracts.connectors.v1.connector_manifest import ConnectorManifest
from neurosphere_core.catalog.labels import (
    EXTRA_LABEL_SINK,
    EXTRA_LABEL_TARGETS,
    MAX_TARGETS_PER_RUN,
    AssetObservation,
    LabelObservationSink,
    LabelRun,
    LabelTargetSource,
    LabelValue,
    LineageObservation,
    normalise_asset_ref,
)
from neurosphere_core.errors import RateLimitedError

from neurosphere_connector_purview.client import Budget, BudgetExhaustedError
from neurosphere_connector_purview.hosts import TOKEN_SCOPE, account_host, cloud_of
from neurosphere_connector_purview.readers import (
    collapse_lineage,
    read_lineage,
    search_assets,
)

__all__ = [
    "CREDENTIAL_UNAVAILABLE",
    "MAX_COLLECTIONS",
    "MAX_REQUESTS_PER_RUN",
    "PurviewConnector",
    "parse_collections",
]

CREDENTIAL_UNAVAILABLE: Final = "connector_credential_unavailable"
BINDING_MISSING: Final = "binding_unavailable"
SETTINGS_INVALID: Final = "connector_settings_invalid"
CLOUD_UNSUPPORTED: Final = "connector_cloud_unsupported"
RATE_LIMITED: Final = "rate_limited"
BUDGET_EXHAUSTED: Final = "run_budget_exhausted"
MAX_COLLECTIONS: Final = 8
MAX_REQUESTS_PER_RUN: Final = 400
_SYSTEM: Final = "purview"


def parse_collections(raw: object) -> tuple[str, ...]:
    """Comma-separated collection names, at most ``MAX_COLLECTIONS``; ``ValueError`` otherwise."""
    if raw is None or raw == "":
        return ()
    if not isinstance(raw, str):
        raise ValueError("collections must be a string")
    names = tuple(dict.fromkeys(n.strip() for n in raw.split(",") if n.strip()))
    if len(names) > MAX_COLLECTIONS or any(len(n) > 128 or not n.isprintable() for n in names):
        raise ValueError("collections holds an unsupported value")
    return names


def _setting(ctx: RunContext, key: str) -> Any:
    raw: Any = ctx.config.settings.get(key)
    return getattr(raw, "root", raw)


_CLASSIFICATION: Final[Literal["classification"]] = "classification"
_TAG: Final[Literal["tag"]] = "tag"


class PurviewConnector(EstateConnector):
    def __init__(self, manifest: ConnectorManifest) -> None:
        super().__init__()
        self._manifest = manifest

    @property
    def manifest(self) -> ConnectorManifest:
        return self._manifest

    async def collect(self, ctx: RunContext) -> RunResult:
        source = ctx.extras.get(EXTRA_LABEL_TARGETS)
        sink = ctx.extras.get(EXTRA_LABEL_SINK)
        if not isinstance(source, LabelTargetSource) or not isinstance(sink, LabelObservationSink):
            return RunResult(reason=BINDING_MISSING)
        if cloud_of(ctx.config.domain_ids[0].root) != "commercial":
            return RunResult(reason=CLOUD_UNSUPPORTED)
        host = account_host(_setting(ctx, "account_name"))
        try:
            collections = parse_collections(_setting(ctx, "collections"))
        except ValueError:
            return RunResult(reason=SETTINGS_INVALID)
        if host is None:
            return RunResult(reason=SETTINGS_INVALID)
        credential = ctx.config.credential
        if credential is None or credential.kind != "managed_identity":
            return RunResult(reason=CREDENTIAL_UNAVAILABLE)
        try:
            token = await ctx.tokens.get(TOKEN_SCOPE)
        except TokenRefusedError:
            return RunResult(reason=CREDENTIAL_UNAVAILABLE)

        targets = {
            t
            for raw in list(await source.targets())[:MAX_TARGETS_PER_RUN]
            if (t := normalise_asset_ref(_SYSTEM, raw)) is not None
        }
        budget = Budget(MAX_REQUESTS_PER_RUN)
        reason: str | None = None
        try:
            found = await search_assets(ctx.http, host, collections, token, budget)
            reason = found.reason
            matched_guid: dict[str, str] = {}
            observed: dict[str, AssetObservation] = {}
            unmatched = 0
            now = ctx.clock()
            for raw in found.assets:
                ref = normalise_asset_ref(_SYSTEM, raw.qualified_name)
                if ref is None or ref not in targets:
                    unmatched += 1
                    continue
                labels = (
                    *(
                        LabelValue(label_kind=_CLASSIFICATION, label_id=n, label_name=n)
                        for n in raw.classifications
                    ),
                    *(LabelValue(label_kind=_TAG, label_id=n, label_name=n) for n in raw.labels),
                )
                previous = observed.get(ref)
                merged = labels if previous is None else previous.labels + labels
                observed[ref] = AssetObservation(
                    asset_ref=ref, source_key=raw.guid, labels=tuple(dict.fromkeys(merged))
                )
                matched_guid[raw.guid] = ref

            lineage: list[LineageObservation] = []
            lineage_complete = False
            if _setting(ctx, "read_lineage") is True and found.assets and found.complete:
                pairs, lineage_complete, lineage_reason = await read_lineage(
                    ctx.http, host, matched_guid, token, budget
                )
                reason = reason or lineage_reason
                lineage = [
                    LineageObservation(from_ref=a, to_ref=b, evidence="purview_lineage")
                    for a, b in collapse_lineage(pairs, matched_guid)
                ]
        except RateLimitedError:
            return RunResult(reason=RATE_LIMITED)
        except BudgetExhaustedError:
            return RunResult(reason=BUDGET_EXHAUSTED)

        if not found.assets and not found.complete and reason is not None:
            # Nothing was read at all: record nothing, so nothing can be removed.
            return RunResult(reason=reason)
        await sink.record(
            LabelRun(
                system=_SYSTEM,
                observed_at=now,
                assets=tuple(observed.values()),
                lineage=tuple(lineage),
                # An empty listing is indistinguishable from a role that sees nothing.
                labels_complete=found.complete and bool(found.assets),
                lineage_complete=lineage_complete and found.complete,
                unmatched_assets=unmatched,
                reason=reason,
            )
        )
        return RunResult(
            coverage=CoverageReport(
                expected_sources=len(targets),
                answered_sources=min(len(observed), len(targets)),
                partial=not found.complete,
            ),
            reason=reason,
        )
