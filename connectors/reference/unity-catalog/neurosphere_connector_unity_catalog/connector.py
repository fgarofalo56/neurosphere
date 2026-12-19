"""The Unity Catalog label connector (PRP-121 item 2). Read-only.

Per run: ask the label projection (``extras["label_targets"]``) which asset references are in
scope, read governed tag keys, table and column tags of the configured catalogs and, with
``read_lineage``, table lineage, and hand ONE ``LabelRun`` (``system: unity_catalog``) to the
projection (``extras["label_sink"]``). The connector holds no store client, creates no entity and
writes nothing to Databricks: every statement is a fixed SELECT (``queries.py``).

* Matching is by the normalised three-level table name against the targets, exact only.
  Unmatched tables are counted, never carried.
* A run that did not read everything (truncated statement, chunk or request cap, failed
  statement, unreadable governed tag table) says so (``labels_complete`` false), so the
  projection removes nothing and effective sensitivity is never lowered by a partial read.
* Lineage between two MATCHED tables becomes an ``inferred`` ``depends_on`` edge in the
  projection; a lineage read that was not complete ends nothing.

Credentials: a managed identity only (``ctx.tokens``). A token is a ``SecretValue``; nothing here
logs, stores or raises a token, header or body.
"""

from __future__ import annotations

from typing import Any, Final

from neurosphere_connector import EstateConnector, RunContext, RunResult, TokenRefusedError
from neurosphere_connector.health import CoverageReport
from neurosphere_contracts.connectors.v1.connector_manifest import ConnectorManifest
from neurosphere_core.catalog.labels import (
    EXTRA_LABEL_SINK,
    EXTRA_LABEL_TARGETS,
    MAX_ASSETS_PER_RUN,
    MAX_LINEAGE_PER_RUN,
    MAX_TARGETS_PER_RUN,
    AssetObservation,
    LabelObservationSink,
    LabelRun,
    LabelTargetSource,
    LineageObservation,
    normalise_asset_ref,
)
from neurosphere_core.errors import RateLimitedError

from neurosphere_connector_unity_catalog.client import Budget, BudgetExhaustedError
from neurosphere_connector_unity_catalog.hosts import (
    TOKEN_SCOPE,
    cloud_of,
    warehouse_id,
    workspace_host,
)
from neurosphere_connector_unity_catalog.readers import (
    read_governed_keys,
    read_lineage,
    read_tags,
)

__all__ = [
    "CREDENTIAL_UNAVAILABLE",
    "MAX_CATALOGS",
    "MAX_REQUESTS_PER_RUN",
    "UnityCatalogConnector",
    "parse_catalogs",
]

CREDENTIAL_UNAVAILABLE: Final = "connector_credential_unavailable"
BINDING_MISSING: Final = "binding_unavailable"
SETTINGS_INVALID: Final = "connector_settings_invalid"
CLOUD_UNSUPPORTED: Final = "connector_cloud_unsupported"
RATE_LIMITED: Final = "rate_limited"
BUDGET_EXHAUSTED: Final = "run_budget_exhausted"
MAX_CATALOGS: Final = 8
MAX_REQUESTS_PER_RUN: Final = 40
_SYSTEM: Final = "unity_catalog"


def parse_catalogs(raw: object) -> tuple[str, ...]:
    """Comma-separated catalog names (1 to ``MAX_CATALOGS``), lower-cased; ``ValueError`` else.

    Unity Catalog stores names in lowercase and forbids periods, spaces and slashes in them.
    """
    if not isinstance(raw, str):
        raise ValueError("catalogs must be a string")
    names = tuple(dict.fromkeys(n.strip().lower() for n in raw.split(",") if n.strip()))
    if not names or len(names) > MAX_CATALOGS:
        raise ValueError("catalogs must name 1 to 8 catalogs")
    for name in names:
        if len(name) > 255 or not name.isprintable() or any(c in name for c in " ./`%\\"):
            # ``%`` is a LIKE wildcard in the lineage prefix: refused. ``_`` (a one-character
            # wildcard) can only widen the read; rows are matched exactly against the targets.
            raise ValueError("catalogs holds an unsupported value")
    return names


def _setting(ctx: RunContext, key: str) -> Any:
    raw: Any = ctx.config.settings.get(key)
    return getattr(raw, "root", raw)


class UnityCatalogConnector(EstateConnector):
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
        host = workspace_host(_setting(ctx, "workspace_host"))
        warehouse = warehouse_id(_setting(ctx, "warehouse_id"))
        try:
            catalogs = parse_catalogs(_setting(ctx, "catalogs"))
        except ValueError:
            return RunResult(reason=SETTINGS_INVALID)
        if host is None or warehouse is None:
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
        now = ctx.clock()
        try:
            governed = await read_governed_keys(ctx.http, host, warehouse, token, budget)
            tags = await read_tags(
                ctx.http, host, warehouse, catalogs, governed.keys, token, budget
            )
            reason = governed.reason or tags.reason
            lineage: list[LineageObservation] = []
            lineage_complete = False
            if _setting(ctx, "read_lineage") is True and tags.complete:
                found = await read_lineage(ctx.http, host, warehouse, catalogs, token, budget)
                reason = reason or found.reason
                lineage_complete = found.complete
                lineage = [
                    LineageObservation(from_ref=a, to_ref=b, evidence="unity_table_lineage")
                    for a, b in found.pairs
                    if a in targets and b in targets
                ][:MAX_LINEAGE_PER_RUN]
        except RateLimitedError:
            return RunResult(reason=RATE_LIMITED)
        except BudgetExhaustedError:
            return RunResult(reason=BUDGET_EXHAUSTED)

        observed = [
            AssetObservation(
                asset_ref=ref,
                labels=tuple(tags.labels.get(ref, {})[k] for k in sorted(tags.labels.get(ref, {}))),
            )
            for ref in sorted(targets & tags.tables)
        ][:MAX_ASSETS_PER_RUN]
        unmatched = len(tags.tables - targets)
        if not tags.tables and not tags.complete:
            # Nothing was read at all: record nothing, so nothing can be removed.
            return RunResult(reason=reason)
        await sink.record(
            LabelRun(
                system=_SYSTEM,
                observed_at=now,
                assets=tuple(observed),
                lineage=tuple(lineage),
                # An empty listing is indistinguishable from a principal that sees nothing.
                labels_complete=tags.complete and bool(tags.tables),
                lineage_complete=lineage_complete and tags.complete,
                unmatched_assets=unmatched,
                reason=reason,
            )
        )
        return RunResult(
            coverage=CoverageReport(
                expected_sources=len(targets),
                answered_sources=min(len(observed), len(targets)),
                partial=not tags.complete,
            ),
            reason=reason,
        )
