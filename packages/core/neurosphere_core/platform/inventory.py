"""Port inventory: one ``PortSpec`` per ``PortName`` (PRP-85 item 4).

After PRP-85 merges, ``PORTS`` is a Tier-2 registry: later PRPs add one implementation path per
line or clear their own ``introduced_by`` flag, never reshape entries. Paths are dotted strings and
are never imported here, so this module loads no vendor SDK and no Azure implementation module.

Regenerate the published page with ``uv run python -m neurosphere_core.platform.inventory --write``
(``--check`` exits 1 when ``docs/dev/platform-ports.md`` has drifted).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.registry import PortName

__all__ = ["PAGE_PATH", "PORTS", "PortSpec", "port", "render_markdown"]

PAGE_PATH = "docs/dev/platform-ports.md"
REGENERATE_COMMAND = "uv run python -m neurosphere_core.platform.inventory --write"

_AZ = DeploymentTarget.AZURE
_AWS = DeploymentTarget.AWS
_GCP = DeploymentTarget.GCP
_K8S = DeploymentTarget.KUBERNETES
_NON_AZURE = (_AWS, _GCP, _K8S)

_P = "neurosphere_core.platform.ports."


@dataclass(frozen=True)
class PortSpec:
    name: PortName
    protocol: str
    """Dotted path of the neutral Protocol."""
    required: bool
    family: str
    implementations: Mapping[DeploymentTarget, tuple[str, ...]]
    """Dotted paths of the implementations per target; absent or empty means none yet."""
    disabled_reason: Mapping[DeploymentTarget, str]
    """Why a target has no implementation today, naming the PRP that adds it."""
    introduced_by: str | None = None
    """The PRP that introduces the port itself; the Protocol path is pending until it merges."""


def _spec(
    name: PortName,
    protocol: str,
    family: str,
    azure: tuple[str, ...],
    *,
    owner: str,
    what: str,
    portable: tuple[str, ...] = (),
    required: bool = True,
    introduced_by: str | None = None,
    azure_reason: str | None = None,
) -> PortSpec:
    """Build an entry. ``portable`` implementations serve AWS, GCP and Kubernetes alike; without
    any, those targets are pending under ``owner``."""
    reasons = {t: f"{owner}: {what} not yet implemented" for t in _NON_AZURE}
    if azure_reason is not None:
        reasons[_AZ] = azure_reason
    return PortSpec(
        name=name,
        protocol=protocol,
        required=required,
        family=family,
        implementations={_AZ: azure, **({t: portable for t in _NON_AZURE} if portable else {})},
        disabled_reason=reasons,
        introduced_by=introduced_by,
    )


_PG = "PostgreSQL store"
_CS = "neurosphere_core."
_PGS = "neurosphere_adapters_postgres.foundation."
_MODELS = "neurosphere_adapters_models."
_AUTH = "neurosphere_adapters_cloudauth."
_KAFKA = "neurosphere_adapters_kafka."
_OBJECTS = "neurosphere_adapters_objectstore."

PORTS: tuple[PortSpec, ...] = (
    _spec(
        PortName.catalog_backend,
        _P + "DocBackend",
        "documents",
        (_CS + "catalog.repo.cosmos.CosmosBackend",),
        owner="PRP-89",
        what=_PG,
        portable=(_PGS + "catalog.PostgresDocBackend",),
    ),
    _spec(
        PortName.catalog_repository,
        _P + "CatalogRepository",
        "documents",
        (_CS + "catalog.repo.cosmos.CosmosCatalogRepository",),
        owner="PRP-89",
        what=_PG,
        portable=(_PGS + "catalog.PostgresCatalogRepository",),
    ),
    _spec(
        PortName.graph_query,
        _P + "GraphQuery",
        "documents",
        (_CS + "catalog.repo.cosmos.CosmosCatalogRepository",),
        owner="PRP-89",
        what="PostgreSQL graph query",
        portable=(_PGS + "catalog.PostgresCatalogRepository",),
    ),
    _spec(
        PortName.review_queue,
        _P + "ReviewQueue",
        "documents",
        (_CS + "catalog.review_queue_cosmos.CosmosReviewQueue",),
        owner="PRP-89",
        what=_PG,
        portable=(_PGS + "review_queue.PostgresReviewQueue",),
    ),
    _spec(
        PortName.policy_store,
        _P + "PolicyRepository",
        "documents",
        (_CS + "auth.scope.cosmos_repository.CosmosPolicyRepository",),
        owner="PRP-89",
        what=_PG,
        portable=(_PGS + "policy.PostgresPolicyRepository",),
    ),
    _spec(
        PortName.policy_admin_store,
        _P + "PolicyAdminRepository",
        "documents",
        (_CS + "auth.scope.policy_admin.CosmosPolicyAdminRepository",),
        owner="PRP-89",
        what=_PG,
        portable=(_PGS + "policy.PostgresPolicyAdminRepository",),
    ),
    _spec(
        PortName.revocation_store,
        _P + "RevocationStore",
        "documents",
        (_CS + "auth.revocation.cosmos_store.CosmosRevocationStore",),
        owner="PRP-89",
        what=_PG,
        portable=(_PGS + "revocation.PostgresRevocationStore",),
    ),
    _spec(
        PortName.revocation_reader,
        _P + "RevocationReader",
        "documents",
        (_CS + "auth.revocation.cosmos_store.CosmosRevocationStore",),
        owner="PRP-89",
        what=_PG,
        portable=(_PGS + "revocation.PostgresRevocationStore",),
    ),
    _spec(
        PortName.audit_store,
        _P + "AuditStore",
        "documents",
        (_CS + "audit.cosmos_store.CosmosAuditStore",),
        owner="PRP-89",
        what=_PG,
        portable=(_PGS + "audit.PostgresAuditStore",),
    ),
    _spec(
        PortName.intent_store,
        _P + "IntentStore",
        "documents",
        (_CS + "actions.cosmos_store.CosmosIntentStore",),
        owner="PRP-91",
        what=_PG,
    ),
    _spec(
        PortName.execution_control,
        _P + "ExecutionControl",
        "documents",
        (_CS + "actions.cosmos_store.CosmosExecutionControl",),
        owner="PRP-91",
        what=_PG,
    ),
    _spec(
        PortName.hitl_store,
        _P + "HitlStore",
        "documents",
        (_CS + "hitl_cosmos.store.CosmosHitlStore",),
        owner="PRP-91",
        what=_PG,
    ),
    _spec(
        PortName.decision_store,
        _P + "DecisionStore",
        "documents",
        (_CS + "hitl_cosmos.store.CosmosDecisionStore",),
        owner="PRP-91",
        what=_PG,
    ),
    _spec(
        PortName.ledger_store,
        _P + "LedgerStore",
        "documents",
        (_CS + "ledger.cosmos.CosmosLedgerStore",),
        owner="PRP-90",
        what=_PG,
    ),
    _spec(
        PortName.ledger_reader,
        _P + "LedgerReader",
        "documents",
        (_CS + "ledger.service.StoreLedgerReader",),
        owner="PRP-90",
        what="PostgreSQL ledger store behind the reader",
    ),
    _spec(
        PortName.aggregate_store,
        _P + "AggregateStore",
        "documents",
        (_CS + "aggregates.cosmos.CosmosAggregateStore",),
        owner="PRP-90",
        what=_PG,
    ),
    _spec(
        PortName.recommendation_store,
        _P + "RecommendationStore",
        "documents",
        (_CS + "recommendations.cosmos_store.CosmosRecommendationStore",),
        owner="PRP-91",
        what=_PG,
    ),
    _spec(
        PortName.evaluation_store,
        _P + "EvaluationStore",
        "documents",
        (_CS + "evaluation.cosmos_store.CosmosEvaluationStore",),
        owner="PRP-91",
        what=_PG,
    ),
    _spec(
        PortName.price_snapshot_store,
        _P + "PriceSnapshotStore",
        "documents",
        (_CS + "pricing.cosmos_store.CosmosPriceSnapshotStore",),
        owner="PRP-90",
        what=_PG,
    ),
    _spec(
        PortName.admin_config_store,
        _P + "AdminConfigRepository",
        "documents",
        (_CS + "admin.cosmos_store.CosmosAdminConfigRepository",),
        owner="PRP-89",
        what=_PG,
        portable=(_PGS + "admin_config.PostgresAdminConfigRepository",),
    ),
    _spec(
        PortName.mcp_server_store,
        _P + "McpServerStore",
        "documents",
        (_CS + "mcp.cosmos_store.CosmosMcpServerStore",),
        owner="PRP-91",
        what=_PG,
    ),
    _spec(
        PortName.register_store,
        _P + "RegisterStore",
        "documents",
        (_CS + "deploy.register.cosmos_store.CosmosRegisterStore",),
        owner="PRP-91",
        what=_PG,
    ),
    _spec(
        PortName.gateway_store,
        _P + "GatewayStore",
        "documents",
        (_CS + "gateway.cosmos_store.CosmosGatewayStore",),
        owner="PRP-91",
        what=_PG,
    ),
    _spec(
        PortName.event_publisher,
        _P + "EventPublisher",
        "events",
        ("neurosphere_api.ingest.publisher.EventHubsPublisher",),
        owner="PRP-92",
        what="Kafka publisher",
        portable=(_KAFKA + "publisher.KafkaPublisher",),
    ),
    _spec(
        PortName.event_consumer,
        "neurosphere_core.eventstream.EventConsumer",
        "events",
        ("neurosphere_workers.ingestion.consumer.IngestionConsumer",),
        owner="PRP-92",
        what="Kafka consumer",
        portable=(_KAFKA + "consumer.KafkaEventConsumer",),
    ),
    _spec(
        PortName.object_store,
        "neurosphere_core.objectstore.ObjectStore",
        "objects",
        ("azure.storage.blob.aio.ContainerClient",),
        owner="PRP-92",
        what="S3 or GCS object store",
        portable=(_OBJECTS + "s3.S3ObjectStore", _OBJECTS + "gcs.GcsObjectStore"),
    ),
    _spec(
        PortName.search,
        _P + "AuthorizedSearch",
        "search",
        (_CS + "search.azure.client.AzureAuthorizedSearch",),
        owner="PRP-91",
        what="PostgreSQL full-text search",
    ),
    _spec(
        PortName.index_sink,
        _P + "IndexSink",
        "search",
        (_CS + "search.indexer.AzureIndexSink",),
        owner="PRP-91",
        what="PostgreSQL index sink",
    ),
    _spec(
        PortName.token_provider,
        _P + "TokenProvider",
        "identity",
        (),
        owner="PRP-94",
        what="workload-identity token provider",
        portable=(
            _AUTH + "tokens.providers.RdsTokenProvider",
            _AUTH + "tokens.providers.GoogleTokenProvider",
            _AUTH + "tokens.providers.SecretTokenProvider",
        ),
        required=False,
        azure_reason=(
            "no neutral adapter yet: Azure composition builds DefaultAzureCredential directly "
            "(PRP-87)"
        ),
    ),
    _spec(
        PortName.secret_reader,
        _P + "SecretReader",
        "secrets",
        (
            "neurosphere_workers.connector_config.keyvault.KeyVaultSecretReader",
            "neurosphere_api.notifications.keyvault.KeyVaultSecretReader",
        ),
        owner="PRP-94",
        what="secret reader",
        portable=(_AUTH + "reader_set.ReaderSet",),
        required=False,
    ),
    _spec(
        PortName.model_adapter,
        _P + "ModelAdapter",
        "models",
        (
            _CS + "copilot.models.approved_endpoint.ApprovedEndpointAdapter",
            _CS + "copilot.models.foundry_agent.FoundryAgentAdapter",
        ),
        owner="PRP-95",
        what="OpenAI-compatible, Bedrock or Vertex model adapter",
        portable=(
            _MODELS + "openai_compatible.OpenAICompatibleAdapter",
            _MODELS + "bedrock.BedrockAdapter",
            _MODELS + "vertex.VertexAdapter",
        ),
        required=False,
    ),
    _spec(
        PortName.judge,
        _P + "Judge",
        "models",
        (_CS + "evaluation.endpoint_judge.EndpointJudge",),
        owner="PRP-95",
        what="endpoint judge",
        portable=(
            _CS + "evaluation.endpoint_judge.EndpointJudge",
            _MODELS + "bedrock.BedrockJudge",
        ),
        required=False,
    ),
    _spec(
        PortName.telemetry_exporter,
        _P + "TelemetryExporterFactory",
        "telemetry",
        (_CS + "observability.telemetry._azure_exporters",),
        owner="PRP-95",
        what="OTLP exporter",
        portable=(_CS + "observability.telemetry.otlp_exporters",),
        required=False,
    ),
    _spec(
        PortName.siem_sink,
        _P + "SiemSink",
        "telemetry",
        (_CS + "audit.siem_eventhubs.EventHubsSiemSink",),
        owner="PRP-92",
        what="Kafka SIEM sink",
        portable=(_KAFKA + "siem.KafkaSiemSink",),
        required=False,
    ),
    _spec(
        PortName.analytics,
        _P + "AnalyticsAdapter",
        "analytics",
        (
            _CS + "analytics.fabric.FabricAnalytics",
            _CS + "analytics.synapse.adapter.SynapseAnalytics",
            _CS + "analytics.databricks.adapter.DatabricksAnalytics",
        ),
        owner="PRP-95",
        what="PostgreSQL analytics dialect",
        portable=(_CS + "analytics.postgres.adapter.PostgresAnalytics",),
        required=False,
    ),
)

_BY_NAME: dict[PortName, PortSpec] = {spec.name: spec for spec in PORTS}


def port(name: PortName | str) -> PortSpec:
    """Return the spec for ``name``; raises ``ValueError`` for an unknown port."""
    try:
        return _BY_NAME[PortName(name)]
    except (KeyError, ValueError):
        raise ValueError(f"unknown port: {name!r}") from None


def _cell(spec: PortSpec, target: DeploymentTarget) -> str:
    paths = spec.implementations.get(target, ())
    if paths:
        return "<br>".join(f"`{p}`" for p in paths)
    return spec.disabled_reason.get(target, "").replace("|", "/")


def render_markdown() -> str:
    """Render ``docs/dev/platform-ports.md`` (deterministic, no timestamps)."""
    lines = [
        "# Platform ports",
        "",
        "<!-- GENERATED FILE. Do not edit by hand. -->",
        "",
        f"Generated from `neurosphere_core.platform.inventory`. Regenerate with "
        f"`{REGENERATE_COMMAND}`; CI fails when this page drifts.",
        "",
        "Each port is a neutral Protocol the product depends on. Azure paths are the current "
        "implementations. An empty cell for another target names the PRP that adds it; a port "
        "with an introducing PRP has no Protocol on main yet. `Required` is false for ports a "
        "deployment may run without. Availability, feature maturity and authorization are "
        "separate gates: a listed implementation is not a compliance or authorization claim.",
        "",
        "| Port | Family | Required | Protocol | Azure | AWS | GCP | Kubernetes | Introduced by |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for spec in PORTS:
        cells = [
            f"`{spec.name.value}`",
            spec.family,
            "yes" if spec.required else "no",
            f"`{spec.protocol}`",
            _cell(spec, _AZ),
            _cell(spec, _AWS),
            _cell(spec, _GCP),
            _cell(spec, _K8S),
            spec.introduced_by or "",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    return "\n".join(lines)


def _page(root: Path) -> Path:
    return root / PAGE_PATH


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate docs/dev/platform-ports.md.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="write the page")
    group.add_argument("--check", action="store_true", help="exit 1 when the page has drifted")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[4]
    target = _page(root)
    text = render_markdown()
    if args.write:
        target.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {PAGE_PATH}")
        return 0
    current = target.read_text(encoding="utf-8") if target.exists() else ""
    if current.replace("\r\n", "\n") != text:
        print(f"{PAGE_PATH} is stale; run: {REGENERATE_COMMAND}", file=sys.stderr)
        return 1
    print(f"{PAGE_PATH} is up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
