"""Role registry: each role name maps to a builder that wires it from settings.

A builder receives the process :class:`RuntimeConfig` and a per-attempt ``ClientLifetime`` and
returns a :class:`~neurosphere_workers.runtime.supervisor.RoleRunnable`. Everything is built
against the Cosmos/Blob/Event Hubs factories in ``neurosphere_core.clients``; no role imports
``services/api``. Missing role-specific configuration raises ``RoleConfigError`` (terminal for
that role only); infrastructure errors propagate and the supervisor retries with backoff.

Role -> class:

* ``ingestion``       ``IngestionConsumer`` (Event Hubs -> ledger/archive/outbox)
* ``projections``     ``OutboxReader`` -> ``CatalogProjection`` (sink ``catalog``)
* ``aggregates``      ``OutboxReader`` -> ``AggregateProjection`` (sink ``aggregates``)
* ``actions``         ``ActionExecutorWorker`` (only intents in ``executing``); write targets
                      from ``NS_FOUNDRY_*``/``NS_APIM_*`` (:func:`register_write_targets`),
                      plus ``ReviewReconcileWorker`` (closes stale maker-checker items) in the
                      same process on the same services (:func:`actions_role`)
* ``hitl_timers``     ``HitlTimerWorker``
* ``lifecycle``       ``LifecycleWorker``
* ``recommendations`` periodic ``run_pipeline``
* ``evaluation``      periodic online ``EvaluationService`` run
* ``gateway_poll``    ``GatewayPoller`` (APIM gateway logs -> ingest API; idles if unconfigured)
* ``azure_monitor_ai`` ``AzureMonitorAiPoller`` (GenAI spans -> ingest API; idles if unconfigured)
* ``foundry_discovery`` Foundry agents/deployments -> draft catalog (idles if unconfigured)
"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import httpx
from neurosphere_connector.write import WriteTargetRegistry
from neurosphere_connector_foundry import (
    FoundryDiscoveryConnector,
    RestProjectReader,
    default_token_provider,
    project_endpoint,
)
from neurosphere_connector_foundry_actions import create_swap_connector
from neurosphere_core.actions import ActionAuditor, ActionService
from neurosphere_core.actions.audit import AuditRepositoryActionAuditor
from neurosphere_core.actions.targets import (
    ACTION_CONNECTORS,
    APIM_GATEWAY_CONNECTOR,
    PLATFORM_CONTROL_CONNECTOR,
)
from neurosphere_core.admin.runtime import judge_init_args, load_stored_settings
from neurosphere_core.audit.repository import AuditRepository
from neurosphere_core.capabilities import load_matrix
from neurosphere_core.catalog.graph import RepositoryGraphQuery
from neurosphere_core.clients import ClientLifetime, arm_client
from neurosphere_core.cloud import CloudName, Settings, load_settings
from neurosphere_core.copilot.models.endpoints import AdapterConfig, endpoint_problem
from neurosphere_core.deploy.fabric import FabricProvisioner
from neurosphere_core.deploy.register import CustomerScopedRegister, LiveInventory, RegisterStore
from neurosphere_core.errors import CapabilityUnavailableError, InvalidSchemaError, ValidationIssue
from neurosphere_core.evaluation.calibration import LabelSet, ingest_labels
from neurosphere_core.evaluation.endpoint_judge import EndpointJudge
from neurosphere_core.evaluation.judge import Judge, RecordedFixtureJudge
from neurosphere_core.evaluation.registry import (
    DatasetItem,
    DatasetVersion,
    Dimension,
    EvaluationRegistry,
    JudgeConfig,
    RubricVersion,
)
from neurosphere_core.evaluation.store import EvaluationStore
from neurosphere_core.gateway import (
    GatewayRegistration,
    GatewayStore,
)
from neurosphere_core.gateway.models import GATEWAY_ID_PATTERN
from neurosphere_core.hitl import HitlService
from neurosphere_core.hitl.decisions import DecisionLog
from neurosphere_core.ledger import PriceTable
from neurosphere_core.lifecycle import TargetRegistry
from neurosphere_core.lifecycle.settings import LifecycleSettings
from neurosphere_core.objectstore import ObjectStore
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.registry import PortName
from neurosphere_core.platform.target import DeploymentTarget
from neurosphere_core.pricing import InMemoryPriceSnapshotStore
from neurosphere_core.pricing.models import PriceSnapshot
from neurosphere_core.scope import IdentityScope
from neurosphere_core.search.fixture import FixtureSearchIndex
from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_workers.actions import (
    ActionExecutor,
    ActionExecutorWorker,
    ReviewItemCompletion,
    ReviewReconcileWorker,
)
from neurosphere_workers.actions.apim import (
    ApplyRecords,
    GatewayArm,
    PublicationRecorder,
    PublicationRecordingExecutor,
    build_apim_gateway_connector,
    build_http_apim_gateway_connector,
)
from neurosphere_workers.actions.deploy import (
    ArmProvisioner,
    DeployConnector,
    FabricObserver,
    PlanApprovals,
)
from neurosphere_workers.admin_platform import ledger_price_table, load_review_policies
from neurosphere_workers.agent_identity import ResolvingRecordSource, ResolvingTraceEventSource
from neurosphere_workers.agent_identity.wiring import (
    CountersRole,
    LazyScopeProvider,
    build_agent_identity_resolver,
)
from neurosphere_workers.aggregates.handler import AggregateProjection
from neurosphere_workers.aggregates.sources import StoreLedgerSource
from neurosphere_workers.archive.settings import ArchiveSettings
from neurosphere_workers.connector_config import (
    ConnectorIdle,
    resolve_azure_monitor_ai_settings,
    resolve_billing_export_settings,
    resolve_foundry_discovery_settings,
    resolve_gateway_poll_settings,
)
from neurosphere_workers.detections.role import build_detections
from neurosphere_workers.evaluation.budget import BudgetLedger, BudgetLimits
from neurosphere_workers.evaluation.labels import (
    HitlLabelSource,
    SampleConfig,
    open_calibration_sample,
)
from neurosphere_workers.evaluation.models import ItemOutcome
from neurosphere_workers.evaluation.pipeline import (
    CalibrationSettings,
    OfflineStage,
    PipelineSummary,
)
from neurosphere_workers.evaluation.pipeline import (
    run_pipeline as run_evaluation_pipeline,
)
from neurosphere_workers.evaluation.service import (
    EvaluationService,
    OfflineRunConfig,
    OnlineRunConfig,
)
from neurosphere_workers.hitl_timers.worker import HitlTimerWorker
from neurosphere_workers.ingestion.billing_export import (
    BillingExportPoller,
)
from neurosphere_workers.ingestion.consumer import IngestionConsumer
from neurosphere_workers.ingestion.foundry_discovery import (
    FoundryDiscoveryPoller,
    ProjectTarget,
)
from neurosphere_workers.ingestion.gateway_poll import (
    GatewayPoller,
    IngestClient,
    default_connector_factory,
)
from neurosphere_workers.ingestion.scope_guard import ScopeGuardedTick
from neurosphere_workers.ingestion.settings import IngestionSettings
from neurosphere_workers.ingestion.wiring import build_pipeline_deps
from neurosphere_workers.lifecycle.assembly import LifecycleParts, assemble, build_targets
from neurosphere_workers.policy_eval.assembly import build_policy_eval
from neurosphere_workers.projections.catalog import CatalogProjection
from neurosphere_workers.projections.catalog.scope import ScopeProvider
from neurosphere_workers.projections.outbox import (
    SINK_AGGREGATES,
    SINK_CATALOG,
    OutboxReader,
    SinkHandler,
)
from neurosphere_workers.publication import CatalogPublicationRecorder
from neurosphere_workers.recommendations.pipeline import run_pipeline, run_pipeline_archive
from neurosphere_workers.recommendations.projection.models import CandidatePairConfig
from neurosphere_workers.runtime.adapters import (
    IdleRole,
    IngestionRole,
    MultiWorkerRole,
    PeriodicTick,
    TickWorker,
    WorkerRole,
)
from neurosphere_workers.runtime.archive_reader import (
    ArchiveReader,
    ArchiveRecordSource,
    ArchiveTraceEventSource,
)
from neurosphere_workers.runtime.backends import (
    AnyPort,
    PlatformControlBackends,
    WorkerBackends,
    WorkerPortName,
    provider_module,
    select_worker_backends,
)
from neurosphere_workers.runtime.checkpoint import CheckpointStore
from neurosphere_workers.runtime.identity import PolicyStack, build_identity, build_policy_stack
from neurosphere_workers.runtime.price_refresh import PriceTableRefresher
from neurosphere_workers.runtime.rechecker import build_permission_rechecker
from neurosphere_workers.runtime.roles import PlatformBackendMissingError, RoleConfigError
from neurosphere_workers.runtime.search_wiring import wrap_catalog_for_search
from neurosphere_workers.runtime.settings import (
    ApimWriteSettings,
    AuthSettings,
    CatalogProjectionSettings,
    EvalSettings,
    FoundryWriteSettings,
    RecommendationSettings,
    StoreSettings,
    WorkerSettings,
)
from neurosphere_workers.runtime.supervisor import RoleFactory, RoleRunnable
from neurosphere_workers.sources_status import (
    ObservedGatewayStore,
    StatusRecordingTick,
    cosmos_repository,
    idle_recording,
    observe_billing,
    observe_foundry,
    observe_gateway,
)

if TYPE_CHECKING:
    # PRP-108: annotation only; the module itself is imported lazily (cyclic-import rule).
    from neurosphere_workers.actions.platform_control import PlatformControlStores

# Vendor-neutral annotation aliases: the concrete SDK objects (a Cosmos client and its database
# proxy, an async token credential) are built by the provider backend and passed through opaquely.
type AsyncTokenCredential = Any
type CosmosClient = Any
type DatabaseProxy = Any

__all__ = [
    "BUILDERS",
    "SUPPORTED_WRITE_CONNECTORS",
    "DeploySources",
    "DeployWriteSettings",
    "RoleBuilder",
    "RuntimeConfig",
    "WriteTargetEntry",
    "WriteTargetSeams",
    "WriteTargetSources",
    "WriteTargetsFromStoreSettings",
    "compose_action_executor",
    "load_deploy_write_settings",
    "load_write_target_entries",
    "load_write_target_settings",
    "load_write_targets_from_store_settings",
    "register_deploy_target",
    "register_write_targets",
    "role_factories",
    "write_target_entries",
]

logger = logging.getLogger("neurosphere.workers.runtime")

_CATALOG_CONTAINER: Final = "catalog"
_AGGREGATES_CONTAINER: Final = "aggregates"
_LEDGER_CONTAINER: Final = "cost-ledger"
_OUTBOX_CONTAINER: Final = "outbox"
_OUTBOX_CHECKPOINT_CONTAINER: Final = "outbox-checkpoints"
_AUDIT_CONTAINER: Final = "audit"
_AUDIT_TAIL_CONTAINER: Final = "audit_tail"
_LOCAL_COSMOS_DEFAULT: Final = "http://localhost:8081"
_PRUNE_INTERVAL_SECONDS: Final = 3600.0
_LIFECYCLE_NO_SOURCE: Final = "lifecycle_no_job_source"


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    """Everything a role builder reads (settings objects, never raw environment)."""

    settings: Settings
    worker: WorkerSettings
    store: StoreSettings
    auth: AuthSettings

    @classmethod
    def from_env(cls) -> RuntimeConfig:
        return cls(load_settings(), WorkerSettings(), StoreSettings(), AuthSettings())

    @property
    def customer_id(self) -> str:
        customer = self.auth.resolved_customer_id(self.settings.env)
        if customer is None:
            raise RoleConfigError("customer_id_missing")
        return customer

    @property
    def tenant_id(self) -> str | None:
        return self.worker.tenant_id or self.auth.tenant_id

    @property
    def cloud(self) -> str:
        return self.settings.cloud_profile.cloud.value


RoleBuilder = Callable[[RuntimeConfig, ClientLifetime], Awaitable[RoleRunnable]]


# --------------------------------------------------------------------------------------------
# shared plumbing


def _backends(cfg: RuntimeConfig) -> WorkerBackends:
    """The backends of the active NS_PLATFORM (Azure unless set; never an Azure fallback)."""
    return select_worker_backends(cfg.settings)


async def _cosmos(cfg: RuntimeConfig, lifetime: ClientLifetime) -> CosmosClient:
    client: CosmosClient = await _backends(cfg).aport(
        WorkerPortName.documents,
        cfg.settings,
        lifetime=lifetime,
        database=cfg.store.database,
        cosmos_account=cfg.store.cosmos_account,
    )
    return client


def _database(cfg: RuntimeConfig, client: CosmosClient) -> DatabaseProxy:
    return client.get_database_client(cfg.store.database)


def _runtime_checkpoints(cfg: RuntimeConfig, client: CosmosClient) -> CheckpointStore:
    """Durable checkpoints for batch roles: the shared outbox-checkpoints container."""
    checkpoints: CheckpointStore = _backends(cfg).port(
        WorkerPortName.runtime_checkpoints,
        cfg.settings,
        documents=client,
        database=cfg.store.database,
        customer_id=cfg.customer_id,
    )
    return checkpoints


def _archive_container(
    cfg: RuntimeConfig, lifetime: ClientLifetime, purpose: str = "replay"
) -> ObjectStore:
    """The archive container as an ObjectStore (purpose picks the container settings)."""
    store: ObjectStore = _backends(cfg).port(
        PortName.object_store, cfg.settings, lifetime=lifetime, purpose=purpose
    )
    return store


def _tick_role(name: str, tick: Callable[[], Awaitable[None]], cfg: RuntimeConfig) -> WorkerRole:
    return WorkerRole(TickWorker(name, tick), idle_seconds=cfg.worker.poll_seconds)


def _drain_tick(
    reader: OutboxReader, sink: str, customer_id: str, handler: SinkHandler
) -> Callable[[], Awaitable[None]]:
    async def tick() -> None:
        result = await reader.drain(sink, customer_id, handler)
        if not result.ok:
            # Exception class name only. The entry stays at the checkpoint and is retried.
            logger.warning(
                "outbox sink stopped at a failing entry",
                extra={"event": "worker.sink_stalled", "sink": sink, "error": result.error},
            )

    return tick


async def _price_snapshots(cfg: RuntimeConfig) -> InMemoryPriceSnapshotStore:
    """Load every price snapshot through the backend seam (a thread, never the event loop)."""
    load = _backends(cfg).port(
        WorkerPortName.price_snapshot_loader,
        cfg.settings,
        database=cfg.store.database,
        cosmos_account=cfg.store.cosmos_account,
    )
    snapshots: list[PriceSnapshot] = await load()
    return InMemoryPriceSnapshotStore(snapshots)


async def _list_price_snapshots(cfg: RuntimeConfig) -> list[PriceSnapshot]:
    return (await _price_snapshots(cfg)).list_snapshots()


def _config_error(pointer: str, detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(detail, errors=[ValidationIssue(pointer, detail)], reason="config")


# --------------------------------------------------------------------------------------------
# ingestion


async def build_ingestion(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    base = IngestionSettings()
    ingestion = base.model_copy(
        update={
            "cosmos_database": cfg.store.database,
            "cosmos_account": base.cosmos_account or cfg.store.cosmos_account,
        }
    )
    deps = await build_pipeline_deps(
        cfg.settings,
        lifetime=lifetime,
        ingestion=ingestion,
        price_table=await ledger_price_table(cfg),
    )
    client = _backends(cfg).port(
        PortName.event_consumer, cfg.settings, lifetime=lifetime, ingestion=ingestion
    )
    return IngestionRole(IngestionConsumer(client, deps, ingestion))


# --------------------------------------------------------------------------------------------
# projections and aggregates


def _store(cfg: RuntimeConfig, port: AnyPort, cosmos: CosmosClient, **options: Any) -> Any:
    """A document store over the shared client, built by the active platform's backend."""
    return _backends(cfg).port(
        port, cfg.settings, documents=cosmos, database=cfg.store.database, **options
    )


async def _astore(cfg: RuntimeConfig, port: AnyPort, cosmos: CosmosClient, **options: Any) -> Any:
    """:func:`_store` for an async port."""
    return await _backends(cfg).aport(
        port, cfg.settings, documents=cosmos, database=cfg.store.database, **options
    )


def _lazy_scopes(cfg: RuntimeConfig, cosmos: CosmosClient) -> LazyScopeProvider:
    """The worker's scope provider, built on first use so a role that never needed a tenant at
    build time still builds (a missing tenant then fails the lookup, which retries)."""

    def build() -> ScopeProvider:
        stack = build_policy_stack(
            cfg.settings, cosmos=cosmos, auth=cfg.auth, store=cfg.store, tenant_id=cfg.tenant_id
        )
        identity = build_identity(
            cfg.settings, stack=stack, worker=cfg.worker, customer_id=cfg.customer_id
        )
        return identity.scope_provider

    return LazyScopeProvider(build)


def _catalog(cfg: RuntimeConfig, cosmos: CosmosClient) -> Any:
    """The catalog repository over the shared client's database."""
    return _store(cfg, WorkerPortName.catalog_store, cosmos, db=_database(cfg, cosmos))


def _identity_resolver(cfg: RuntimeConfig, cosmos: CosmosClient, scopes: ScopeProvider) -> Any:
    """PRP-137: one alias resolver per role, over the catalog in the worker's own scope."""
    return build_agent_identity_resolver(_catalog(cfg, cosmos), scopes)


def _outbox_reader(cfg: RuntimeConfig, cosmos: CosmosClient) -> OutboxReader:
    reader: OutboxReader = _store(
        cfg, WorkerPortName.outbox_reader, cosmos, db=_database(cfg, cosmos)
    )
    return reader


def _aggregate_stores(cfg: RuntimeConfig, cosmos: CosmosClient) -> tuple[Any, StoreLedgerSource]:
    """``(aggregate store, ledger source)`` of the aggregates projection."""
    store, ledger = _store(cfg, WorkerPortName.aggregate_stores, cosmos, db=_database(cfg, cosmos))
    return store, StoreLedgerSource(ledger)


async def build_projections(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    customer = cfg.customer_id
    cosmos = await _cosmos(cfg, lifetime)
    stack = build_policy_stack(
        cfg.settings, cosmos=cosmos, auth=cfg.auth, store=cfg.store, tenant_id=cfg.tenant_id
    )
    identity = build_identity(cfg.settings, stack=stack, worker=cfg.worker, customer_id=customer)
    resolver = _identity_resolver(cfg, cosmos, identity.scope_provider)
    review_queue, quarantine = _store(cfg, WorkerPortName.projection_stores, cosmos)
    source = ResolvingTraceEventSource(
        ArchiveTraceEventSource(ArchiveReader(_archive_container(cfg, lifetime))), resolver
    )
    projection = CatalogProjection(
        repository=wrap_catalog_for_search(
            cfg.cloud,
            cfg.settings.cloud_profile,
            lifetime,
            _catalog(cfg, cosmos),
        ),
        review_queue=review_queue,
        source=source,
        scope_provider=identity.scope_provider,
        quarantine=quarantine,
        quarantine_warn=CatalogProjectionSettings().quarantine_warn,
    )
    tick = _drain_tick(_outbox_reader(cfg, cosmos), SINK_CATALOG, customer, projection.handle)
    drafts = projection.stats
    return CountersRole(
        _tick_role("projections", tick, cfg),
        lambda: {
            **resolver.stats.snapshot(),
            "agent_drafts_created": drafts.agent_drafts_created,
            "agent_drafts_existing": drafts.agent_drafts_existing,
            "agent_undiscoverable_no_domain": drafts.agent_undiscoverable_no_domain,
            "agent_draft_out_of_scope": drafts.agent_draft_out_of_scope,
            "agent_draft_collision": drafts.agent_draft_collision,
        },
    )


async def build_aggregates(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    customer = cfg.customer_id
    cosmos = await _cosmos(cfg, lifetime)
    initial = await _list_price_snapshots(cfg)
    refresher = PriceTableRefresher(
        partial(_list_price_snapshots, cfg), initial, cfg.worker.price_refresh_seconds
    )
    reader = _outbox_reader(cfg, cosmos)
    store, ledger = _aggregate_stores(cfg, cosmos)
    resolver = _identity_resolver(cfg, cosmos, _lazy_scopes(cfg, cosmos))
    events = ResolvingTraceEventSource(
        ArchiveTraceEventSource(ArchiveReader(_archive_container(cfg, lifetime))), resolver
    )

    def make_projection(prices: PriceTable) -> AggregateProjection:
        return AggregateProjection(store=store, ledger=ledger, events=events, prices=prices)

    projection = make_projection(refresher.table)

    async def prune_job() -> None:
        await _prune(projection, customer)

    prune = PeriodicTick(prune_job, _PRUNE_INTERVAL_SECONDS)

    async def tick() -> None:
        nonlocal projection
        # Swap only here, between drains, so an entry never sees two price tables.
        if await refresher.refresh_if_due():
            projection = make_projection(refresher.table)
        await _drain_tick(reader, SINK_AGGREGATES, customer, projection.handle)()
        await prune()

    return CountersRole(_tick_role("aggregates", tick, cfg), resolver.stats.snapshot)


@dataclass(slots=True)
class ResolvingHandlers:
    """The aggregates and catalog handlers over resolving sources (PRP-137 re-resolution job)."""

    reader: ArchiveReader
    store: Any
    aggregates: AggregateProjection
    catalog: CatalogProjection
    resolver: Any


async def build_resolving_handlers(
    cfg: RuntimeConfig, lifetime: ClientLifetime
) -> ResolvingHandlers:
    """Public for ``python -m neurosphere_workers.agent_identity``: same wiring as the roles."""
    cosmos = await _cosmos(cfg, lifetime)
    stack = build_policy_stack(
        cfg.settings, cosmos=cosmos, auth=cfg.auth, store=cfg.store, tenant_id=cfg.tenant_id
    )
    identity = build_identity(
        cfg.settings, stack=stack, worker=cfg.worker, customer_id=cfg.customer_id
    )
    resolver = _identity_resolver(cfg, cosmos, identity.scope_provider)
    review_queue, quarantine = _store(cfg, WorkerPortName.projection_stores, cosmos)
    reader = ArchiveReader(_archive_container(cfg, lifetime))
    events = ResolvingTraceEventSource(ArchiveTraceEventSource(reader), resolver)
    refresher = PriceTableRefresher(
        partial(_list_price_snapshots, cfg),
        await _list_price_snapshots(cfg),
        cfg.worker.price_refresh_seconds,
    )
    store, ledger = _aggregate_stores(cfg, cosmos)
    aggregates = AggregateProjection(
        store=store, ledger=ledger, events=events, prices=refresher.table
    )
    catalog = CatalogProjection(
        repository=wrap_catalog_for_search(
            cfg.cloud,
            cfg.settings.cloud_profile,
            lifetime,
            _catalog(cfg, cosmos),
        ),
        review_queue=review_queue,
        source=events,
        scope_provider=identity.scope_provider,
        quarantine=quarantine,
        quarantine_warn=CatalogProjectionSettings().quarantine_warn,
    )
    return ResolvingHandlers(reader, store, aggregates, catalog, resolver)


async def _prune(projection: AggregateProjection, customer_id: str) -> None:
    await projection.prune(customer_id)


# --------------------------------------------------------------------------------------------
# actions, hitl timers, lifecycle


class _NoReviewerAuthorizer:
    """Timers never authorize a reviewer; this fails closed if anything ever asks."""

    async def can_review(
        self, principal_id: str, customer_id: str, domain_id: str, permission: Any
    ) -> bool:
        return False


def _audit(cfg: RuntimeConfig, cosmos: CosmosClient) -> AuditRepository:
    return AuditRepository(_store(cfg, WorkerPortName.audit_chain, cosmos))


async def _hitl_service(
    cfg: RuntimeConfig, cosmos: CosmosClient, audit: AuditRepository
) -> HitlService:
    # Imported here, not at module level: the notifications modules reference RuntimeConfig,
    # and a module-level import would make an import cycle with this module (CodeQL
    # py/unsafe-cyclic-import).
    from neurosphere_workers.notifications.wiring import build_outbox_notifier

    hitl_store, decision_store = _store(cfg, WorkerPortName.hitl_stores, cosmos)
    return HitlService(
        hitl_store,
        DecisionLog(audit, decision_store),
        audit,
        # PRP-44: the stored review policy over the built-in defaults (applied at startup).
        await load_review_policies(cfg, cosmos),
        _NoReviewerAuthorizer(),
        # PRP-107: queue assignment/escalation events in the notification outbox.
        notifiers=tuple(n for n in (build_outbox_notifier(cfg, cosmos),) if n is not None),
    )


async def build_connector_runner(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    """The ``connector_runner`` role (PRP-117); imported lazily (CodeQL cyclic-import rule)."""
    from neurosphere_workers.connector_runner.build import build_connector_runner as _build

    return await _build(cfg, lifetime)


async def build_notifications(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    """The ``notifications`` role (PRP-107); its builder is imported lazily, as above."""
    from neurosphere_workers.notifications.builder import build_notifications as _build

    _require_backend(cfg, WorkerPortName.azure_workload_identity)
    return await _build(cfg, lifetime)


async def build_budget_eval(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    """The ``budget_eval`` role (PRP-115); its builder is imported lazily, as above."""
    from neurosphere_workers.budget_eval.build import build_budget_eval as _build

    return await _build(cfg, lifetime)


async def build_alerting(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    """The ``alerting`` role (PRP-132); its builder is imported lazily, as above."""
    from neurosphere_workers.alerting.build import build_alerting as _build

    return await _build(cfg, lifetime)


async def build_attestation(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    """The ``attestation`` role (PRP-130); its builder is imported lazily, as above."""
    from neurosphere_workers.attestation.build import build_attestation as _build

    return await _build(cfg, lifetime)


def warn_if_actions_idle(registry: WriteTargetRegistry) -> bool:
    """Log one structured warning when no write target is registered; returns True if idle.

    An empty registry is the designed fail-closed state (per-connector ENABLED flags default off),
    but the role must never start and silently do nothing. Only the warning is emitted: the
    ``actions`` role also runs the review-reconcile sweep (real work that needs no write target),
    so the role stays ``running`` rather than ``idle``.
    """
    if registry.names():
        return False
    logger.warning(
        "actions role is idle by configuration: no write target is enabled; "
        "set NS_FOUNDRY_ENABLED and/or NS_APIM_ENABLED (with their target settings)",
        extra={
            "event": "worker.actions_idle_by_config",
            "enable_flags": ["NS_FOUNDRY_ENABLED", "NS_APIM_ENABLED"],
        },
    )
    return True


async def build_actions(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    cosmos = await _cosmos(cfg, lifetime)
    stack = build_policy_stack(
        cfg.settings, cosmos=cosmos, auth=cfg.auth, store=cfg.store, tenant_id=cfg.tenant_id
    )
    audit = _audit(cfg, cosmos)
    auditor = AuditRepositoryActionAuditor(audit)
    store, control = _store(cfg, WorkerPortName.action_stores, cosmos)
    rechecker = build_permission_rechecker(cfg.settings, stack)
    service = ActionService(store, auditor=auditor, rechecker=rechecker, execution_control=control)
    # Write connectors come ONLY from NS_FOUNDRY_*/NS_APIM_* (see register_write_targets). With
    # neither configured the registry is empty and every intent fails closed with
    # capability_unavailable (no connector call, no pretend change).
    registry, gateways = await _action_write_targets(cfg, lifetime, cosmos)
    # PRP-108: the platform-control target (NeuroSphere's own governed state) unless
    # NS_PLATFORM_CONTROL_ENABLED=false. Imported lazily: worker role modules importing each
    # other at module level trip CodeQL py/unsafe-cyclic-import.
    from neurosphere_workers.actions.platform_control import (
        compose_platform_control_executor,
        load_platform_control_settings,
        register_platform_control_target,
    )

    try:
        platform_settings = load_platform_control_settings()
    except ValueError:
        raise RoleConfigError("platform_control_settings_invalid") from None
    if platform_settings.enabled:
        register_platform_control_target(
            registry,
            _platform_control_stores(cfg, lifetime, cosmos, audit),
            settings=platform_settings,
        )
    hitl = await _hitl_service(cfg, cosmos, audit)
    options: dict[str, Any] = {
        "execution_control": control,
        "worker_id": cfg.worker.worker_id or f"{socket.gethostname()}-{os.getpid()}",
        "on_finished": ReviewItemCompletion(hitl, auditor=auditor),
        "gateways": gateways,
    }
    if APIM_GATEWAY_CONNECTOR in registry.names():
        # PRP-112: gateway_policy_apply is re-compiled against the binding before it applies.
        options["gateway_enforcement"] = _gateway_enforcement_sources(cfg, cosmos)
    recorder = _publication_recorder(cfg, cosmos, audit, stack, registry)
    if PLATFORM_CONTROL_CONNECTOR in registry.names():
        # Binds the executed intent's ids and approval for the connector (and keeps the APIM
        # publication hand-off when a recorder is wired).
        executor = compose_platform_control_executor(
            service, registry, approvals=hitl, auditor=auditor, recorder=recorder, **options
        )
    else:
        executor = compose_action_executor(
            service, registry, auditor=auditor, recorder=recorder, **options
        )
    warn_if_actions_idle(registry)
    return actions_role(
        cfg,
        executor_worker=ActionExecutorWorker(executor, store),
        hitl=hitl,
        actions=service,
        auditor=auditor,
        checkpoints=_runtime_checkpoints(cfg, cosmos),
    )


def _gateway_enforcement_sources(cfg: RuntimeConfig, cosmos: CosmosClient) -> Any:
    """PRP-112: the PRP-105 policy and binding stores the executor re-reads at execution."""
    from neurosphere_workers.actions.targets import GatewayEnforcementSources

    backends: PlatformControlBackends = _store(
        cfg,
        WorkerPortName.platform_control_backends,
        cosmos,
        db=_database(cfg, cosmos),
        cloud=cfg.cloud,
    )
    return GatewayEnforcementSources(policies=backends.policies, bindings=backends.bindings)


def _platform_control_stores(
    cfg: RuntimeConfig, lifetime: ClientLifetime, cosmos: CosmosClient, audit: AuditRepository
) -> PlatformControlStores:
    """PRP-108: the worker's platform-control stores over the role's Cosmos client (the local
    emulator under ``NS_ENV=local``): PRP-105 definitions, bindings and ``PolicyLifecycle``,
    PRP-103 capture policies, the catalog, the ``platform_control_snapshots`` container, the
    audit chain and the worker's OWN derived scope (built on first use)."""
    from neurosphere_core.catalog.graph.access import AccessEngine
    from neurosphere_core.governance.policy import PolicyLifecycle
    from neurosphere_core.governance.policy.rules import RuleBuildContext, build_rule_registry

    from neurosphere_workers.actions.platform_control import PlatformControlStores
    from neurosphere_workers.policy_eval.assembly import interaction_finding_reader

    backends: PlatformControlBackends = _store(
        cfg,
        WorkerPortName.platform_control_backends,
        cosmos,
        db=_database(cfg, cosmos),
        cloud=cfg.cloud,
    )
    catalog = backends.catalog
    scopes = _lazy_scopes(cfg, cosmos)
    policies = backends.policies
    bindings = backends.bindings
    rules = build_rule_registry(
        RuleBuildContext(
            catalog=catalog,
            metrics=backends.metrics,
            access=AccessEngine(catalog, RepositoryGraphQuery(catalog, FixtureSearchIndex([]))),
            cosmos_client=cosmos,
            cloud=cfg.cloud,
            scope_provider=scopes,
            clock=partial(datetime.now, UTC),
        ),
        finding_reader=interaction_finding_reader(cfg, lifetime),
    )
    return PlatformControlStores(
        policies=policies,
        bindings=bindings,
        lifecycle=PolicyLifecycle(policies, bindings, audit, rules, catalog),
        capture_policies=backends.capture_policies,
        catalog=catalog,
        snapshots=backends.snapshots,
        audit=audit,
        scopes=scopes,
        deployment_cloud=cfg.cloud,
        # PRP-109 item 4c: a verified agent_version_suspend resolves the violations it names.
        violations=backends.violations,
    )


def compose_action_executor(
    service: ActionService,
    registry: WriteTargetRegistry,
    *,
    auditor: ActionAuditor,
    recorder: PublicationRecorder | None,
    **options: Any,
) -> ActionExecutor:
    """The plain executor, or (with a ``recorder``) the one that hands a succeeded, verified
    Grant/McpServer publication to the catalog after the executor has returned (PRP-34 item 10)."""
    if recorder is None:
        return ActionExecutor(service, registry, **options)
    return PublicationRecordingExecutor(
        service, registry, recorder=recorder, auditor=auditor, **options
    )


def _publication_recorder(
    cfg: RuntimeConfig,
    cosmos: CosmosClient,
    audit: AuditRepository,
    stack: PolicyStack,
    registry: WriteTargetRegistry,
) -> CatalogPublicationRecorder | None:
    """The catalog recorder, only when an APIM gateway connector is registered.

    The recorder writes with the worker's OWN derived workload scope (it needs ``catalog.curate``
    in the entity's domain); ``RoleConfigError`` when that identity is not configured, so a
    publishing worker never silently runs without its provenance hand-off.
    """
    if APIM_GATEWAY_CONNECTOR not in registry.names():
        return None
    identity = build_identity(
        cfg.settings, stack=stack, worker=cfg.worker, customer_id=cfg.customer_id
    )
    return CatalogPublicationRecorder(
        _catalog(cfg, cosmos),
        audit,
        identity.scope_provider,
        records=_store(cfg, WorkerPortName.apply_records, cosmos),
    )


def actions_role(
    cfg: RuntimeConfig,
    *,
    executor_worker: ActionExecutorWorker,
    hitl: HitlService,
    actions: ActionService,
    auditor: ActionAuditor,
    checkpoints: CheckpointStore | None = None,
) -> MultiWorkerRole:
    """The ``actions`` role: the executor plus the review-reconcile sweep, on shared services.

    The sweep (PRP-17 audit close-out) closes review items the executor's completion hook could
    not reach; it uses the very HitlService/ActionService/auditor the executor was built with and
    never touches a target system.
    """
    reconcile = ReviewReconcileWorker(
        hitl,
        actions,
        auditor=auditor,
        # cfg.customer_id raises RoleConfigError rather than yielding None: the runtime must never
        # build an unscoped (all-customer) sweep.
        customer_id=cfg.customer_id,
    )
    return MultiWorkerRole(
        [executor_worker, reconcile],
        idle_seconds=cfg.worker.poll_seconds,
        checkpoints=checkpoints,
    )


async def _action_write_targets(
    cfg: RuntimeConfig, lifetime: ClientLifetime, cosmos: CosmosClient
) -> tuple[WriteTargetRegistry, GatewayStore | None]:
    """The executor's registry, plus the gateway registry its APIM binding check reads."""
    try:
        foundry, apim = load_write_target_settings()
        deploy = load_deploy_write_settings()
        from_store = load_write_targets_from_store_settings().from_store
    except ValueError:
        raise RoleConfigError("write_target_settings_invalid") from None
    # PRP-54: stored entries define the targets only behind the explicit switch and only when
    # the store holds at least one; otherwise exactly the env path.
    entries = await load_write_target_entries(cfg, lifetime) if from_store else ()
    gateways: GatewayStore | None = None
    sources = WriteTargetSources()
    if apim.enabled or any(e.target_kind == "apim" for e in entries):
        gateways = await _astore(
            cfg, WorkerPortName.gateway_store, cosmos, db=_database(cfg, cosmos), create=False
        )
        make_records = _store(cfg, WorkerPortName.apim_records, cosmos)

        def records_for(registration: GatewayRegistration) -> ApplyRecords:
            records: ApplyRecords = make_records(registration)
            return records

        sources = WriteTargetSources(gateway_store=gateways, records_for=records_for)
    if deploy.enabled:
        # PRP-55: durable approvals (written by the API) + the Cosmos register + ARM/Fabric
        # provisioners. Without a register container the deploy target is skipped with
        # `deploy_sources_unconfigured` (fail closed).
        sources = replace(sources, deploy=_deploy_sources(cfg, lifetime, cosmos, deploy))
    registry = WriteTargetRegistry()
    await register_write_targets(
        registry,
        settings=cfg.settings,
        customer_id=cfg.auth.resolved_customer_id(cfg.settings.env),
        lifetime=lifetime,
        foundry=foundry,
        apim=apim,
        sources=sources,
        deploy=deploy,
        entries=entries,
    )
    return registry, gateways


def _deploy_sources(
    cfg: RuntimeConfig,
    lifetime: ClientLifetime,
    cosmos: CosmosClient,
    deploy: DeployWriteSettings,
) -> DeploySources | None:
    """The worker's deploy collaborators, or ``None`` when the register container is unset."""
    if deploy.register_container is None:
        return None
    # Imported here so a process that only imports this module (the API's deploy bootstrap)
    # never loads the ARM/Fabric transport.
    from neurosphere_workers.actions.deploy_http import DEFAULT_TIMEOUT
    from neurosphere_workers.actions.deploy_wiring import build_deploy_collaborators

    http = lifetime.register(_ClosableHttp(httpx.AsyncClient(timeout=DEFAULT_TIMEOUT))).client
    built = build_deploy_collaborators(
        profile=cfg.settings.cloud_profile,
        cosmos=cosmos,
        database=cfg.store.database,
        register_container=deploy.register_container,
        http_client=http,
        credential=_LazyCredential(cfg.settings, lifetime).get,
    )
    return DeploySources(
        approvals=built.approvals,
        register=built.register,
        arm=built.arm,
        fabric=built.fabric,
        observer=built.observer,
    )


async def build_hitl_timers(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    cosmos = await _cosmos(cfg, lifetime)
    service = await _hitl_service(cfg, cosmos, _audit(cfg, cosmos))
    return WorkerRole(
        HitlTimerWorker(service),
        idle_seconds=cfg.worker.poll_seconds,
        checkpoints=_runtime_checkpoints(cfg, cosmos),
    )


def _lifecycle_storage_configured(cfg: RuntimeConfig | None) -> bool:
    """Cosmos is reachable by configuration: the emulator locally, else an account name."""
    if cfg is None:
        return False
    if cfg.settings.platform is not DeploymentTarget.AZURE:
        return True  # the platform's database is named by its own settings
    return cfg.settings.env == "local" or bool(cfg.store.cosmos_account)


def _lifecycle_targets(
    cfg: RuntimeConfig, cosmos: CosmosClient, lifetime: ClientLifetime
) -> TargetRegistry:
    """Catalog, ledger, archive and interaction targets over the real stores.

    The archive target is registered only when blob storage is configured (a missing archive
    setting leaves it out, so a request for it fails closed as ``unknown_target``); the
    ``interaction_content`` target likewise needs its index and content backends together. The
    conversation target is not built here (follow-up: it needs the API-hosted store).
    """
    db = _database(cfg, cosmos)
    archive: ObjectStore | None
    try:
        archive = _archive_container(cfg, lifetime, "lifecycle_archive")
    except RoleConfigError as exc:
        logger.warning(
            "lifecycle archive target not registered",
            extra={"event": "worker.lifecycle_archive_off", "reason": exc.reason},
        )
        archive = None
    interaction_index, interaction_blobs = _store(
        cfg, WorkerPortName.interaction_backends, cosmos, lifetime=lifetime
    )
    catalog_documents, ledger_documents = _store(
        cfg,
        WorkerPortName.lifecycle_documents,
        cosmos,
        db=db,
        cloud=cfg.cloud,
        customer_id=cfg.customer_id,
    )
    return build_targets(
        cloud=cfg.cloud,
        customer_id=cfg.customer_id,
        catalog_backend=catalog_documents,
        ledger_backend=ledger_documents,
        archive_container=archive,
        archive_name=ArchiveSettings().container,
        interaction_index=interaction_index,
        interaction_blobs=interaction_blobs,
    )


async def build_lifecycle(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    # Off Azure there is no Cosmos account to be missing: without this the role would idle.
    if cfg is not None:
        _require_backend(cfg, WorkerPortName.lifecycle_stores)
    if not _lifecycle_storage_configured(cfg):
        # Explicitly idle by configuration: reported `idle` with this reason on /healthz and
        # /readyz, never polling, and not counted against readiness.
        logger.warning(
            "lifecycle role is idle: no store of requested jobs is configured",
            extra={"event": "worker.lifecycle_inert", "reason": _LIFECYCLE_NO_SOURCE},
        )
        return IdleRole(_LIFECYCLE_NO_SOURCE)
    try:
        settings = LifecycleSettings()
    except ValidationError:
        raise RoleConfigError("lifecycle_settings_invalid") from None
    customer = cfg.customer_id
    cosmos = await _cosmos(cfg, lifetime)
    jobs, holds, queue, mappings = _store(
        cfg, WorkerPortName.lifecycle_stores, cosmos, customer_id=customer
    )
    parts = LifecycleParts(
        jobs=jobs,
        holds=holds,
        queue=queue,
        mappings=mappings,
        audit=_audit(cfg, cosmos),
        targets=_lifecycle_targets(cfg, cosmos, lifetime),
    )
    _engine, worker = assemble(
        parts,
        settings,
        customer_id=customer,
        cloud=cfg.cloud,  # type: ignore[arg-type]
    )
    return WorkerRole(
        worker,
        idle_seconds=cfg.worker.poll_seconds,
        checkpoints=_runtime_checkpoints(cfg, cosmos),
    )


# --------------------------------------------------------------------------------------------
# recommendations and evaluation


def _pairs(path: Path | None) -> CandidatePairConfig:
    if path is None:
        return CandidatePairConfig(config_id="pairs-none", version="0", pairs=())
    try:
        return CandidatePairConfig.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        raise RoleConfigError("pairs_file_invalid") from None


async def build_recommendations(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    rec = RecommendationSettings()
    archive_mode = rec.source == "archive"
    if not archive_mode:
        if rec.data_dir is None:
            raise RoleConfigError("recommendations_data_dir_missing")
        if not rec.data_dir.is_dir():
            raise RoleConfigError("recommendations_data_dir_invalid")
    customer = cfg.customer_id
    cosmos = await _cosmos(cfg, lifetime)
    stack = build_policy_stack(
        cfg.settings, cosmos=cosmos, auth=cfg.auth, store=cfg.store, tenant_id=cfg.tenant_id
    )
    identity = build_identity(cfg.settings, stack=stack, worker=cfg.worker, customer_id=customer)
    store = _store(cfg, WorkerPortName.recommendation_store, cosmos)
    pairs = _pairs(rec.pairs_file)
    data_dir = rec.data_dir
    container: ObjectStore | None = None
    catalog: Any | None = None
    if archive_mode:
        # Read-only inputs: the redacted archive and the live catalog. The duplicate detector
        # never searches, so the graph gets an empty in-scope index.
        container = _archive_container(cfg, lifetime)
        catalog = _catalog(cfg, cosmos)

    async def job() -> None:
        scope = await identity.scope_provider.get()
        prices = await _price_snapshots(cfg)
        if container is not None and catalog is not None:
            summary = await run_pipeline_archive(
                ArchiveReader(container),  # fresh per run: no stale index, no sticky truncation
                graph=RepositoryGraphQuery(catalog, FixtureSearchIndex([])),
                lister=catalog,
                scope=scope,
                store=store,
                prices=prices,
                pairs=pairs,
                created_at=datetime.now(UTC),
                lookback_days=rec.lookback_days,
            )
        else:
            assert data_dir is not None
            summary = await run_pipeline(
                data_dir,
                scope=scope,
                store=store,
                prices=prices,
                pairs=pairs,
                created_at=datetime.now(UTC),
            )
        logger.info(
            "recommendations pipeline finished",
            extra={
                "event": "worker.recommendations",
                "stored": summary.stored,
                "source": rec.source,
                "archive_truncated": summary.archive_truncated,
                "archive_skipped": summary.archive_skipped,
            },
        )

    tick = PeriodicTick(job, rec.interval_seconds)
    return _tick_role("recommendations", tick, cfg)


def _read_json(directory: Path, name: str, key: str) -> list[Any]:
    try:
        doc = json.loads((directory / name).read_text(encoding="utf-8"))
        return list(doc[key])
    except (OSError, ValueError, KeyError, TypeError):
        raise RoleConfigError("evaluation_data_invalid") from None


def _evaluation_registry(
    directory: Path, evaluation: EvalSettings
) -> tuple[EvaluationRegistry, RubricVersion, JudgeConfig]:
    registry = EvaluationRegistry()
    try:
        for raw in _read_json(directory, "datasets.json", "datasets"):
            registry.datasets.register(DatasetVersion.model_validate(raw))
        for raw in _read_json(directory, "rubrics.json", "rubrics"):
            registry.rubrics.register(RubricVersion.model_validate(raw))
        for raw in _read_json(directory, "judge_configs.json", "judge_configs"):
            registry.judge_configs.register(JudgeConfig.model_validate(raw))
    except ValueError:
        raise RoleConfigError("evaluation_data_invalid") from None
    rubric = registry.rubrics.get(evaluation.rubric_id, evaluation.rubric_version)
    judge = registry.judge_configs.get(evaluation.judge_config_id, evaluation.judge_config_version)
    if rubric is None:
        raise RoleConfigError("evaluation_rubric_unregistered")
    if judge is None:
        raise RoleConfigError("evaluation_judge_unregistered")
    if registry.datasets.get(evaluation.frame_dataset_id, evaluation.frame_dataset_version) is None:
        # The sampling frame describes the archive itself (redacted spans); it carries no items
        # of its own beyond this descriptor.
        registry.datasets.register(
            DatasetVersion.build(
                dataset_id=evaluation.frame_dataset_id,
                version=evaluation.frame_dataset_version,
                kind="sampling_frame",
                dimensions=rubric.dimensions,
                items=(
                    DatasetItem(
                        item_id="frame-archive",
                        dimension=rubric.dimensions[0],
                        classification="public",
                        payload={"frame": "redacted archive spans"},
                    ),
                ),
                data_state="redacted",
                created_at="2026-01-01T00:00:00Z",
            )
        )
    return registry, rubric, judge


def _evaluation_judge(
    cfg: RuntimeConfig,
    evaluation: EvalSettings,
    directory: Path,
    credential: Callable[[], AsyncTokenCredential],
) -> Judge:
    """The judge for both stages. ``endpoint`` fails closed (never falls back to fixtures) and
    builds the credential only when selected; no request is made at build time."""
    if evaluation.judge == "fixture":
        try:
            return RecordedFixtureJudge.from_file(directory / "judge_fixtures.json")
        except (OSError, ValueError):
            raise RoleConfigError("evaluation_fixtures_invalid") from None
    cloud: Any = cfg.cloud
    problem = endpoint_problem(cloud, evaluation.judge_endpoint)
    if problem is not None:
        raise RoleConfigError(f"evaluation_judge_{problem[0]}")
    try:
        adapter = AdapterConfig(
            kind="approved_endpoint",
            endpoint=evaluation.judge_endpoint,
            deployment=evaluation.judge_deployment,
            api_version=evaluation.judge_api_version,
        )
    except ValidationError:
        raise RoleConfigError("evaluation_judge_config_invalid") from None
    try:
        return EndpointJudge(adapter, cloud=cloud, credential=credential())
    except CapabilityUnavailableError as exc:
        raise RoleConfigError(f"evaluation_judge_{exc.reason or 'unavailable'}") from None


def _pilot_datasets(registry: EvaluationRegistry, evaluation: EvalSettings) -> list[DatasetVersion]:
    """Registered pilot datasets (latest version each); misconfiguration fails the role build."""
    ids = evaluation.pilot_ids
    if not ids:
        return []
    if evaluation.pilot_domain_id is None:
        raise RoleConfigError("evaluation_pilot_domain_missing")
    if evaluation.pilot_subject_id is None:
        raise RoleConfigError("evaluation_pilot_subject_missing")
    found: list[DatasetVersion] = []
    for ident in ids:
        dataset = registry.datasets.latest(ident)
        if dataset is None:
            raise RoleConfigError("evaluation_pilot_dataset_unregistered")
        found.append(dataset)
    return found


@dataclass(frozen=True)
class _OfflineEvaluation:
    """Offline pilot + calibration + HITL label loop for the ``evaluation`` role (PRP-16 item 10).

    Per dataset: run the pipeline with a fresh ledger; the labels come from the SAME run's
    per-item outcomes (decided calibration review items); afterwards a new calibration sample is
    opened so the next run has items to label. Everything is authorized under the worker scope.
    """

    registry: EvaluationRegistry
    rubric: RubricVersion
    judge_config: JudgeConfig
    judge: Judge
    store: EvaluationStore
    hitl: HitlService
    datasets: tuple[DatasetVersion, ...]
    settings: EvalSettings
    customer_id: str
    cloud: str
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))

    def _ledger(self) -> BudgetLedger:
        ev = self.settings
        return BudgetLedger(
            run_limits=BudgetLimits(tokens=ev.run_token_budget, cost=Decimal(ev.run_cost_budget)),
            domain_limits=BudgetLimits(
                tokens=ev.domain_token_budget, cost=Decimal(ev.domain_cost_budget)
            ),
        )

    def _require_scope(self, scope: IdentityScope) -> str:
        domain = self.settings.pilot_domain_id
        if (
            domain is None
            or scope.customer_id != self.customer_id
            or domain not in set(scope.allowed_domains)
        ):
            raise RoleConfigError("evaluation_pilot_domain_out_of_scope")
        return domain

    async def run(self, scope: IdentityScope) -> list[PipelineSummary]:
        domain = self._require_scope(scope)
        subject = self.settings.pilot_subject_id
        if subject is None:
            raise RoleConfigError("evaluation_pilot_subject_missing")
        now = self.clock()
        return [
            await self._run_dataset(scope, domain, subject, f"offline-{now:%Y%m%dt%H%M%Sz}-{n}", d)
            for n, d in enumerate(self.datasets)
        ]

    async def _run_dataset(
        self, scope: IdentityScope, domain: str, subject: str, run_id: str, dataset: DatasetVersion
    ) -> PipelineSummary:
        judges: dict[Dimension, JudgeConfig] = {
            d: self.judge_config for d in dataset.dimensions if d in self.rubric.dimensions
        }
        sources: list[HitlLabelSource] = []

        async def labels_for(outcomes: Sequence[ItemOutcome]) -> LabelSet | None:
            source = await HitlLabelSource(
                scope=scope, outcomes=outcomes, rubric=self.rubric, hitl=self.hitl
            ).load()
            sources.append(source)
            return ingest_labels(source) if source.labels() else None

        summary = await run_evaluation_pipeline(
            registry=self.registry,
            judge=self.judge,
            matrix=load_matrix(),
            store=self.store,
            ledger=self._ledger(),
            clock=self.clock,
            offline=OfflineStage(
                dataset=dataset,
                config=OfflineRunConfig(
                    run_id=run_id,
                    cloud=self.cloud,  # type: ignore[arg-type]
                    rubric=self.rubric,
                    judges=judges,
                    customer_id=self.customer_id,
                    domain_id=domain,
                    subject_id=subject,
                ),
            ),
            labels_for=labels_for,
            calibration=CalibrationSettings(seed=self.settings.seed),
        )
        sample = await open_calibration_sample(
            scope=scope,
            outcomes=summary.offline.outcomes,
            rubric=self.rubric,
            hitl=self.hitl,
            clock=self.clock,
            config=SampleConfig(
                seed=self.settings.seed,
                max_per_call=self.settings.calibration_sample_cap,
                per_stratum=self.settings.calibration_sample_cap,
            ),
            # Item 14: one CalibrationSample per newly opened review item, so the reviewer sees
            # the dataset item and the verdict instead of an opaque subject_ref.
            samples=self.store,
            dataset=dataset,
        )
        logger.info(
            "offline evaluation finished",
            extra={
                "event": "worker.evaluation_offline",
                "dataset": dataset.dataset_id,
                "status": summary.offline.status,
                "results_stored": summary.results_stored,
                "calibrations_stored": summary.calibrations_stored,
                "uncalibrated_judges": len(summary.uncalibrated_judges),
                "labels": len(sources[0].labels()) if sources else 0,
                "labels_unmatched": sources[0].unmatched if sources else 0,
                "sample_eligible": sample.eligible,
                "sample_opened": len(sample.opened),
                "sample_already_open": sample.already_open,
            },
        )
        return summary


async def build_evaluation(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    evaluation = EvalSettings()
    if evaluation.data_dir is None:
        raise RoleConfigError("evaluation_data_dir_missing")
    # PRP-45: a stored ``judge`` setting beats NS_WORKER_EVAL_JUDGE* (init arguments, A2). One
    # bounded read at role start; no store or a failed read keeps env (A5). The cloud rule is
    # NOT applied here: ``_evaluation_judge`` refuses a cross-cloud endpoint with its existing
    # ``evaluation_judge_*`` reason, so the role fails and no call is ever made.
    try:
        admin_config: Any = _backends(cfg).port(
            WorkerPortName.admin_config,
            cfg.settings,
            lifetime=lifetime,
            database=cfg.store.database,
            cosmos_account=cfg.store.cosmos_account,
        )
    except PortUnavailableError:
        raise
    except Exception:
        admin_config = None
    if admin_config is not None:
        stored = await load_stored_settings(admin_config, cfg.customer_id, cloud=None)
        judge_setting = stored.setting("judge")
        if judge_setting is not None:
            evaluation = EvalSettings(**judge_init_args(judge_setting))
    directory = evaluation.data_dir
    if directory is None:  # same env as above; kept for the type checker
        raise RoleConfigError("evaluation_data_dir_missing")
    registry, rubric, judge_config = _evaluation_registry(directory, evaluation)
    judge = _evaluation_judge(
        cfg, evaluation, directory, _LazyCredential(cfg.settings, lifetime).get
    )
    pilot = _pilot_datasets(registry, evaluation)
    customer = cfg.customer_id
    cosmos = await _cosmos(cfg, lifetime)
    results = _store(cfg, WorkerPortName.evaluation_store, cosmos)
    resolver = _identity_resolver(cfg, cosmos, _lazy_scopes(cfg, cosmos))
    source = ResolvingRecordSource(
        ArchiveRecordSource(ArchiveReader(_archive_container(cfg, lifetime)), customer), resolver
    )
    matrix = load_matrix()
    cloud = cfg.cloud

    async def online_job() -> None:
        # A fresh ledger per run: the run budget is the bound; the domain budget is per process.
        ledger = BudgetLedger(
            run_limits=BudgetLimits(
                tokens=evaluation.run_token_budget, cost=Decimal(evaluation.run_cost_budget)
            ),
            domain_limits=BudgetLimits(
                tokens=evaluation.domain_token_budget, cost=Decimal(evaluation.domain_cost_budget)
            ),
        )
        service = EvaluationService(judge=judge, matrix=matrix, registry=registry, ledger=ledger)
        now = datetime.now(UTC)
        report = await service.run_online(
            source,
            OnlineRunConfig(
                run_id=f"online-{now:%Y%m%dt%H%M%Sz}",
                cloud=cloud,  # type: ignore[arg-type]
                rubric=rubric,
                judges=dict.fromkeys(rubric.dimensions, judge_config),
                frame_dataset_id=evaluation.frame_dataset_id,
                frame_dataset_version=evaluation.frame_dataset_version,
                rate=evaluation.rate,
                seed=evaluation.seed,
            ),
        )
        for result in report.results:
            await results.put_result(result)
        logger.info(
            "online evaluation finished",
            extra={"event": "worker.evaluation", "status": report.status},
        )

    online_tick = PeriodicTick(online_job, evaluation.interval_seconds)
    if not pilot:
        logger.info(
            "offline evaluation stage idles: no pilot datasets configured",
            extra={"event": "worker.evaluation_offline_idle"},
        )
        return CountersRole(_tick_role("evaluation", online_tick, cfg), resolver.stats.snapshot)

    stack = build_policy_stack(
        cfg.settings, cosmos=cosmos, auth=cfg.auth, store=cfg.store, tenant_id=cfg.tenant_id
    )
    identity = build_identity(cfg.settings, stack=stack, worker=cfg.worker, customer_id=customer)
    offline = _OfflineEvaluation(
        registry=registry,
        rubric=rubric,
        judge_config=judge_config,
        judge=judge,
        store=results,
        hitl=await _hitl_service(cfg, cosmos, _audit(cfg, cosmos)),
        datasets=tuple(pilot),
        settings=evaluation,
        customer_id=customer,
        cloud=cloud,
    )

    async def offline_job() -> None:
        await offline.run(await identity.scope_provider.get())

    offline_tick = PeriodicTick(offline_job, evaluation.offline_interval_seconds)

    async def tick() -> None:
        # Independent stages: one failing must not starve the other; the first error surfaces.
        failure: Exception | None = None
        for stage in (online_tick, offline_tick):
            try:
                await stage()
            except Exception as exc:
                failure = failure or exc
        if failure is not None:
            raise failure

    return CountersRole(_tick_role("evaluation", tick, cfg), resolver.stats.snapshot)


# --------------------------------------------------------------------------------------------
# gateway_poll (part of ``all``; a no-op until NS_GATEWAY_POLL_* is configured)


class _ClosableHttp:
    """``ClientLifetime.register`` closes with ``close()``; httpx spells it ``aclose()``."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def close(self) -> None:
        await self.client.aclose()


def _require_backend(cfg: RuntimeConfig, port: AnyPort) -> None:
    """Refuse before any settings read when the platform has no backend for ``port``.

    The idle path of a role never builds a store, so without this check a platform with no
    backend would "build" it and fail on every tick instead of exiting (clarification 15).
    """
    if not _backends(cfg).supports(port):
        raise PortUnavailableError(
            "platform_backend_missing",
            f"no backend for {port.value} on {cfg.settings.platform.value}",
        )


async def build_gateway_poll(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    _require_backend(cfg, WorkerPortName.documents)
    _require_backend(cfg, WorkerPortName.gateway_store)
    poll = await resolve_gateway_poll_settings(cfg, lifetime)
    status_repo = cosmos_repository(lambda: _cosmos(cfg, lifetime), database=cfg.store.database)
    if isinstance(poll, ConnectorIdle) or poll.unconfigured:
        # Part of ``all``: with no gateway polling configured (or its stored config disabled),
        # idle gracefully (one info line).
        logger.info(
            "gateway_poll not configured; role idles",
            extra={"event": "worker.gateway_poll_unconfigured"},
        )
        idle = idle_recording("gateway_poll", poll, status_repo, customer_id=cfg.customer_id)
        return _tick_role("gateway_poll", idle, cfg)
    assert not isinstance(poll, ConnectorIdle)
    if not poll.domains:
        raise RoleConfigError("gateway_poll_domain_ids_missing")
    if poll.api_base_url is None:
        raise RoleConfigError("gateway_poll_api_base_url_missing")
    if poll.producer_secret is None:
        raise RoleConfigError("gateway_poll_producer_secret_missing")
    customer = cfg.customer_id
    cosmos = await _cosmos(cfg, lifetime)
    gateway_store = await _astore(
        cfg,
        WorkerPortName.gateway_store,
        cosmos,
        db=_database(cfg, cosmos),
        create=cfg.settings.env == "local",
    )
    http = lifetime.register(_ClosableHttp(httpx.AsyncClient(timeout=httpx.Timeout(30.0))))
    metrics_app_id = poll.metrics_app_id
    if metrics_app_id is not None and cfg.cloud == "government":
        # No App Insights Government host is verified, so the metrics poll stays commercial-only.
        logger.warning(
            "gateway_poll metrics poll skipped: unsupported in Government",
            extra={"event": "worker.gateway_poll_metrics_government_skipped"},
        )
        metrics_app_id = None
    observed = ObservedGatewayStore(gateway_store)
    poller = GatewayPoller(
        metrics_app_id=metrics_app_id,
        store=observed,
        ingest=IngestClient(
            http.client,
            base_url=poll.api_base_url,
            producer_id=poll.producer_id,
            secret=poll.producer_secret.get_secret_value(),
        ),
        settings=poll,
        customer_id=customer,
        domain_ids=poll.domains,
        cloud=cfg.cloud,
        connector_factory=default_connector_factory(poll.allow_unverified_government),
    )
    recorded = StatusRecordingTick(
        "gateway_poll",
        ScopeGuardedTick(poller.tick, _lazy_scopes(cfg, cosmos), poll.domains),
        lambda: observe_gateway(observed.drain()),
        status_repo,
        customer_id=customer,
        before=observed.drain,
    )
    return _tick_role("gateway_poll", PeriodicTick(recorded, poll.interval_seconds), cfg)


# --------------------------------------------------------------------------------------------
# azure_monitor_ai (part of ``all``; idles until configured; stored config wins, else env)


async def build_azure_monitor_ai(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    _require_backend(cfg, WorkerPortName.azure_monitor_poller)
    settings = await resolve_azure_monitor_ai_settings(cfg, lifetime)
    status_repo = cosmos_repository(lambda: _cosmos(cfg, lifetime), database=cfg.store.database)
    if isinstance(settings, ConnectorIdle) or settings.unconfigured:
        logger.info(
            "azure_monitor_ai not configured; role idles",
            extra={"event": "worker.azure_monitor_ai_unconfigured"},
        )
        idle = idle_recording(
            "azure_monitor_ai", settings, status_repo, customer_id=cfg.customer_id
        )
        return _tick_role("azure_monitor_ai", idle, cfg)
    if settings.domain_id is None:
        raise RoleConfigError("azure_monitor_ai_domain_id_missing")
    if settings.api_base_url is None:
        raise RoleConfigError("azure_monitor_ai_api_base_url_missing")
    if settings.producer_secret is None:
        raise RoleConfigError("azure_monitor_ai_producer_secret_missing")
    if not settings.workspaces:
        raise RoleConfigError("azure_monitor_ai_workspace_ids_missing")
    customer = cfg.customer_id
    cosmos = await _cosmos(cfg, lifetime)
    http = lifetime.register(_ClosableHttp(httpx.AsyncClient(timeout=httpx.Timeout(30.0))))
    poller = _backends(cfg).port(
        WorkerPortName.azure_monitor_poller,
        cfg.settings,
        lifetime=lifetime,
        ingest=IngestClient(
            http.client,
            base_url=settings.api_base_url,
            producer_id=settings.producer_id,
            secret=settings.producer_secret.get_secret_value(),
        ),
        checkpoints=_runtime_checkpoints(cfg, cosmos),
        poller_settings=settings,
        customer_id=customer,
        domain_id=settings.domain_id,
        cloud="government" if cfg.cloud == "government" else "commercial",
        # The factory takes no managed identity client id yet: the default credential is used.
        connector_factory=default_connector_factory(settings.allow_unverified_government),
    )
    recorded = StatusRecordingTick(
        "azure_monitor_ai",
        ScopeGuardedTick(poller.tick, _lazy_scopes(cfg, cosmos), [settings.domain_id]),
        lambda: poller.last_status,
        status_repo,
        customer_id=customer,
    )
    return _tick_role("azure_monitor_ai", PeriodicTick(recorded, settings.interval_seconds), cfg)


# --------------------------------------------------------------------------------------------
# foundry_discovery (part of ``all``; a no-op until NS_FOUNDRY_DISCOVERY_* is configured)


async def build_foundry_discovery(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    _require_backend(cfg, WorkerPortName.documents)
    _require_backend(cfg, WorkerPortName.azure_workload_identity)
    disc = await resolve_foundry_discovery_settings(cfg, lifetime)
    status_repo = cosmos_repository(lambda: _cosmos(cfg, lifetime), database=cfg.store.database)
    if isinstance(disc, ConnectorIdle) or disc.unconfigured:
        logger.info(
            "foundry_discovery not configured; role idles",
            extra={"event": "worker.foundry_discovery_unconfigured"},
        )
        idle = idle_recording("foundry_discovery", disc, status_repo, customer_id=cfg.customer_id)
        return _tick_role("foundry_discovery", idle, cfg)
    assert not isinstance(disc, ConnectorIdle)
    if not disc.project_pairs_raw:
        raise RoleConfigError("foundry_discovery_projects_missing")
    if disc.domain_id is None:
        raise RoleConfigError("foundry_discovery_domain_id_missing")
    if not disc.domain_id_valid:
        raise RoleConfigError("foundry_discovery_domain_id_invalid")
    try:
        projects = disc.parse_projects()
    except ValueError:
        raise RoleConfigError("foundry_discovery_projects_invalid") from None
    cloud = CloudName(cfg.cloud)
    targets: list[ProjectTarget] = []
    for resource, project in projects:
        try:
            endpoint = project_endpoint(cloud, resource, project)
        except ValueError:
            raise RoleConfigError("foundry_discovery_projects_invalid") from None
        http = lifetime.register(_ClosableHttp(httpx.AsyncClient(timeout=httpx.Timeout(30.0))))
        reader = RestProjectReader(
            endpoint=endpoint,
            token_provider=default_token_provider(cloud),
            cloud=cloud,
            client=http.client,
            max_pages=disc.max_pages,
        )
        connector = FoundryDiscoveryConnector(
            reader=reader, cloud=cloud, project_endpoint=endpoint, max_items=disc.max_items
        )
        targets.append(ProjectTarget(project=f"{resource}/{project}", connector=connector))
    customer = cfg.customer_id
    cosmos = await _cosmos(cfg, lifetime)
    stack = build_policy_stack(
        cfg.settings, cosmos=cosmos, auth=cfg.auth, store=cfg.store, tenant_id=cfg.tenant_id
    )
    identity = build_identity(cfg.settings, stack=stack, worker=cfg.worker, customer_id=customer)
    poller = FoundryDiscoveryPoller(
        targets=targets,
        repository=wrap_catalog_for_search(
            cfg.cloud,
            cfg.settings.cloud_profile,
            lifetime,
            _catalog(cfg, cosmos),
        ),
        scope_provider=identity.scope_provider,
        customer_id=customer,
        domain_id=disc.domain_id,
        cloud=cloud.value,
    )
    recorded = StatusRecordingTick(
        "foundry_discovery",
        poller.tick,
        lambda: observe_foundry(poller.last_status),
        status_repo,
        customer_id=customer,
    )
    return _tick_role("foundry_discovery", PeriodicTick(recorded, disc.interval_seconds), cfg)


# --------------------------------------------------------------------------------------------
# billing_export (part of ``all``; a no-op until NS_BILLING_EXPORT_* is configured)


async def build_billing_export(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    _require_backend(cfg, WorkerPortName.billing_reader)
    export = await resolve_billing_export_settings(cfg, lifetime)
    status_repo = cosmos_repository(lambda: _cosmos(cfg, lifetime), database=cfg.store.database)
    if isinstance(export, ConnectorIdle) or export.unconfigured:
        logger.info(
            "billing_export not configured; role idles",
            extra={"event": "worker.billing_export_unconfigured"},
        )
        idle = idle_recording("billing_export", export, status_repo, customer_id=cfg.customer_id)
        return _tick_role("billing_export", idle, cfg)
    assert not isinstance(export, ConnectorIdle)
    if export.storage_account_url is None:
        raise RoleConfigError("billing_export_storage_account_url_missing")
    if export.container is None:
        raise RoleConfigError("billing_export_container_missing")
    if export.location_problem is not None:
        raise RoleConfigError(export.location_problem[1])
    if export.domain_id is None:
        raise RoleConfigError("billing_export_domain_id_missing")
    if export.api_base_url is None:
        raise RoleConfigError("billing_export_api_base_url_missing")
    if export.producer_secret is None:
        raise RoleConfigError("billing_export_producer_secret_missing")
    if not export.domain_id_valid:
        raise RoleConfigError("billing_export_domain_id_invalid")
    if not export.storage_url_valid:
        raise RoleConfigError("billing_export_storage_account_url_invalid")
    if cfg.cloud != "commercial":
        # The billing connector is Commercial-only (Government export availability is unverified).
        raise RoleConfigError("billing_export_cloud_unsupported")
    # The provider builds the credential, the blob source and the connector (registered for close).
    reader = _backends(cfg).port(
        WorkerPortName.billing_reader, cfg.settings, lifetime=lifetime, export=export
    )
    http = lifetime.register(_ClosableHttp(httpx.AsyncClient(timeout=httpx.Timeout(30.0))))
    poller = BillingExportPoller(
        reader=reader,
        ingest=IngestClient(
            http.client,
            base_url=export.api_base_url,
            producer_id=export.producer_id,
            secret=export.producer_secret.get_secret_value(),
        ),
        customer_id=cfg.customer_id,
        cloud=cfg.cloud,
        source_id=export.source_id,
        domain_id=export.domain_id,
        batch_size=export.batch_size,
    )
    cosmos = await _cosmos(cfg, lifetime)
    recorded = StatusRecordingTick(
        "billing_export",
        ScopeGuardedTick(poller.tick, _lazy_scopes(cfg, cosmos), [export.domain_id]),
        lambda: observe_billing(poller.last_status),
        status_repo,
        customer_id=cfg.customer_id,
    )
    return _tick_role("billing_export", PeriodicTick(recorded, export.interval_seconds), cfg)


# --------------------------------------------------------------------------------------------
# write targets (PRP-35 item 4; shared with the API composition, which imports these names)
#
# A connector reaches a WriteTargetRegistry only when its own ENABLED flag is set, its target
# reference is complete and valid, and its factory returned the WRITE connector. Advisory
# results (Government, a permission shortfall, manage disabled) are skipped with a logged reason
# code and never registered; the registry's own refusal rules (``_check_capable``) still run on
# everything that is registered. One connector per manifest name: a second connector under a
# name already held is skipped (first wins, logged ``write_target_duplicate``), so exactly one
# Foundry account and one APIM gateway can be managed per process.

#: Manifest names a composed registry may hold (``foundry-model-swap``, ``apim-gateway``).
SUPPORTED_WRITE_CONNECTORS: Final = frozenset(ACTION_CONNECTORS.values())
_ARM_TIMEOUT: Final = httpx.Timeout(30.0)
_GATEWAY_ID: Final = re.compile(GATEWAY_ID_PATTERN)


@dataclass(frozen=True, slots=True)
class WriteTargetSources:
    """Where the APIM connector's registration and durable apply records come from."""

    gateway_store: GatewayStore | None = None
    records_for: Callable[[GatewayRegistration], ApplyRecords] | None = None
    deploy: DeploySources | None = None


@dataclass(frozen=True, slots=True)
class WriteTargetSeams:
    """Injected collaborators (tests). Production passes none: every one is built here."""

    credential: AsyncTokenCredential | None = None
    foundry_http: httpx.AsyncClient | None = None
    apim_arm: GatewayArm | None = None
    apim_records: ApplyRecords | None = None


class DeployWriteSettings(BaseSettings):
    """``NS_DEPLOY_APPLY_ENABLED`` (PRP-08 item 14): opt-in for the deploy write connector.

    OFF by default. Even when set, the connector is registered only when its collaborators
    (:class:`DeploySources`) are supplied; there is no secret in this setting. The ``actions``
    role builds them from ``NS_DEPLOY_APPLY_REGISTER_CONTAINER`` (PRP-55: the same name the API
    reads); unset leaves the deploy target unregistered (``deploy_sources_unconfigured``).
    """

    model_config = SettingsConfigDict(env_prefix="NS_DEPLOY_APPLY_", frozen=True, extra="ignore")

    enabled: bool = False
    # The Cosmos container of the ownership register (partition key /deployment_id).
    register_container: str | None = Field(default=None, min_length=1, max_length=255)


@dataclass(frozen=True, slots=True)
class DeploySources:
    """Collaborators of the deploy connector. ``approvals`` must be readable by the process that
    executes (a per-process in-memory store is only valid where API and executor share it);
    ``register`` is wrapped to the deployment's customer here, never used unscoped."""

    approvals: PlanApprovals | None = None
    register: RegisterStore | None = None
    inventory: LiveInventory | None = None
    #: PRP-55: provisioners; a missing one keeps its items ``capability_unavailable``.
    arm: ArmProvisioner | None = None
    fabric: FabricProvisioner | None = None
    observer: FabricObserver | None = None


def load_deploy_write_settings() -> DeployWriteSettings:
    """``NS_DEPLOY_APPLY_*``; a malformed value raises ``ValueError``."""
    try:
        return DeployWriteSettings()
    except ValidationError:
        raise ValueError("deploy write settings are invalid") from None


class WriteTargetsFromStoreSettings(BaseSettings):
    """``NS_WRITE_TARGETS_FROM_STORE`` (PRP-54): honour stored ``write_targets`` entries.

    OFF by default, so a deployment never gains a write path from stored data alone. When on and
    the stored snapshot holds at least one entry, the stored entries define the targets for the
    process and ``NS_FOUNDRY_*``/``NS_APIM_*`` are ignored; otherwise env applies. No hot reload.
    """

    model_config = SettingsConfigDict(env_prefix="NS_WRITE_TARGETS_", frozen=True, extra="ignore")

    from_store: bool = False


def load_write_targets_from_store_settings() -> WriteTargetsFromStoreSettings:
    """``NS_WRITE_TARGETS_FROM_STORE``; a malformed value raises ``ValueError``."""
    try:
        return WriteTargetsFromStoreSettings()
    except ValidationError:
        raise ValueError("write target settings are invalid") from None


_FOUNDRY_ACCOUNT_ID: Final = re.compile(
    r"^/subscriptions/(?P<sub>[0-9a-fA-F-]{36})/resourceGroups/(?P<rg>[^/]+)"
    r"/providers/Microsoft\.CognitiveServices/accounts/(?P<account>[^/]+)$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class WriteTargetEntry:
    """One stored write target (``system.write_target.<kind>``), reduced to what the factories
    need. The ARM resource id is the whole reference: an APIM entry is bound to its gateway
    registration (and so to a domain) by that id; a Foundry entry carries no domain, so it is
    registered without a target key and answers every domain (one account per deployment)."""

    target_kind: str
    resource_id: str
    enabled: bool = True


def write_target_entries(snapshot: Any) -> tuple[WriteTargetEntry, ...]:
    """The stored entries of a ``StoredSettingsSnapshot`` in document-id order."""
    found: list[WriteTargetEntry] = []
    for stored in getattr(snapshot, "write_targets", ()):
        member = stored.setting.write_target
        if member is None:
            continue
        found.append(
            WriteTargetEntry(
                target_kind=member.target_kind,
                resource_id=member.resource_id.root,
                enabled=bool(stored.setting.enabled),
            )
        )
    return tuple(found)


async def load_write_target_entries(
    cfg: RuntimeConfig, lifetime: ClientLifetime
) -> tuple[WriteTargetEntry, ...]:
    """One bounded read of the stored entries; empty (env applies) on any failure."""
    try:
        repository = _backends(cfg).port(
            WorkerPortName.admin_config,
            cfg.settings,
            lifetime=lifetime,
            database=cfg.store.database,
            cosmos_account=cfg.store.cosmos_account,
        )
        snapshot = await load_stored_settings(repository, cfg.customer_id, cloud=None)
    except PortUnavailableError:
        raise
    except Exception:
        _skipped("store", "write_targets_store_unavailable")
        return ()
    if snapshot.status != "loaded":
        _skipped("store", "write_targets_store_unavailable")
        return ()
    return write_target_entries(snapshot)


def load_write_target_settings() -> tuple[FoundryWriteSettings, ApimWriteSettings]:
    """``NS_FOUNDRY_*`` and ``NS_APIM_*``; a malformed value raises ``ValueError``."""
    try:
        return FoundryWriteSettings(), ApimWriteSettings()
    except ValidationError:
        raise ValueError("write target settings are invalid") from None


def _skipped(target: str, reason: str, detail: str | None = None) -> None:
    # Reason codes and fixed connector texts only; never a setting value or an ARM response.
    extra: dict[str, Any] = {"event": "write_target.skipped", "target": target, "reason": reason}
    if detail:
        extra["detail"] = detail
    logger.warning("write target not registered: %s (%s)", target, reason, extra=extra)


def _register(
    registry: WriteTargetRegistry,
    target: str,
    connector: object,
    *,
    target_key: str | None = None,
) -> bool:
    if getattr(connector, "advisory", False):
        _skipped(target, "connector_advisory", str(getattr(connector, "reason", "")) or None)
        return False
    manifest = getattr(connector, "manifest", None)
    name = getattr(manifest, "name", None)
    if name not in SUPPORTED_WRITE_CONNECTORS:
        _skipped(target, "write_target_unsupported")
        return False
    if target_key is None and name in registry.names():
        _skipped(target, "write_target_duplicate")
        return False
    if target_key is not None and registry.holds(name, target_key):
        # Two enabled entries of one connector in ONE domain: first wins, never a random pick.
        _skipped(target, "write_target_duplicate_domain")
        return False
    try:
        registry.register(connector, target_key=target_key)
    except CapabilityUnavailableError as exc:
        _skipped(target, str(exc.reason or "write_target_refused"))
        return False
    logger.info(
        "write target registered: %s",
        name,
        extra={"event": "write_target.registered", "target": target, "connector": name},
    )
    return True


class _LazyCredential:
    """One ``DefaultAzureCredential`` per composition, created on first use and closed with the
    lifetime (the ``_archive_container`` pattern); never created when nothing is enabled."""

    def __init__(self, settings: Settings, lifetime: ClientLifetime) -> None:
        self._settings = settings
        self._lifetime = lifetime
        self._value: AsyncTokenCredential | None = None

    def get(self) -> AsyncTokenCredential:
        if self._value is None:
            # The Azure provider builds the credential (loaded by name, never imported here).
            created: AsyncTokenCredential = self._lifetime.register(
                provider_module().new_credential(self._settings.cloud_profile.login_host)
            )
            self._value = created
            return created
        return self._value


async def _foundry_target(
    foundry: FoundryWriteSettings,
    settings: Settings,
    lifetime: ClientLifetime,
    seams: WriteTargetSeams,
    credential: Callable[[], AsyncTokenCredential],
) -> object | None:
    if not foundry.enabled:
        return None
    try:
        # The account lives in the DEPLOYMENT's cloud; Government yields the advisory connector.
        account = foundry.account_ref(settings.cloud_profile.cloud)
    except ValueError:
        _skipped("foundry", "foundry_config_invalid")
        return None
    if account is None:
        _skipped("foundry", "foundry_config_incomplete")
        return None
    http = seams.foundry_http
    if http is None:
        http = lifetime.register(_ClosableHttp(httpx.AsyncClient(timeout=_ARM_TIMEOUT))).client
    # Reads permissions only (Permissions - List For Resource); write access unproven -> advisory.
    return await create_swap_connector(account, seams.credential or credential(), client=http)


async def _apim_target(
    apim: ApimWriteSettings,
    settings: Settings,
    customer_id: str | None,
    lifetime: ClientLifetime,
    sources: WriteTargetSources,
    seams: WriteTargetSeams,
    credential: Callable[[], AsyncTokenCredential],
) -> object | None:
    if not apim.enabled:
        return None
    if apim.gateway_id is None or apim.domain_id is None:
        _skipped("apim", "apim_config_incomplete")
        return None
    if not _GATEWAY_ID.fullmatch(apim.gateway_id):
        _skipped("apim", "apim_config_invalid")
        return None
    if customer_id is None:
        _skipped("apim", "customer_id_missing")
        return None
    store = sources.gateway_store
    if store is None:
        _skipped("apim", "gateway_store_unconfigured")
        return None
    registration = await store.get(customer_id, apim.domain_id, apim.gateway_id)
    if registration is None:
        _skipped("apim", "gateway_not_registered")
        return None
    if registration.cloud != settings.cloud_profile.cloud.value:
        # Never manage a gateway in another cloud than the deployment's (no bridging).
        _skipped("apim", "gateway_cloud_mismatch")
        return None
    records = seams.apim_records
    if records is None and sources.records_for is not None:
        records = sources.records_for(registration)
    if records is None:
        _skipped("apim", "apim_records_unconfigured")
        return None
    if seams.apim_arm is not None:
        return build_apim_gateway_connector(
            registration, seams.apim_arm, store=store, records=records
        )
    profile = settings.cloud_profile
    http = lifetime.register(_ClosableHttp(arm_client(profile, credential())))
    return build_http_apim_gateway_connector(
        registration, http.client, profile=profile, store=store, records=records
    )


def register_deploy_target(
    registry: WriteTargetRegistry,
    *,
    settings: Settings,
    customer_id: str | None,
    deploy: DeployWriteSettings,
    sources: DeploySources | None,
) -> bool:
    """Register the deploy connector when opted in and fully wired; True when registered.

    Fail closed: disabled is silent; enabled without a customer or without approvals/register
    collaborators is skipped with a logged reason (the deploy intents stay advisory and nothing
    acts). The register is wrapped to ``customer_id`` and the connector is bound to it, so it can
    neither read nor write another customer's rows nor act on another customer's target. The
    ARM/Fabric provisioners come from ``sources`` (the worker wires real ones, the API plan-only
    stand-ins); a missing one keeps its items ``capability_unavailable``. Uninstall is dry-run
    only.
    """
    if not deploy.enabled:
        return False
    if customer_id is None:
        _skipped("deploy", "customer_id_missing")
        return False
    if sources is None or sources.approvals is None or sources.register is None:
        _skipped("deploy", "deploy_sources_unconfigured")
        return False
    connector = DeployConnector(
        cloud=settings.cloud_profile.cloud,
        customer_id=customer_id,
        approvals=sources.approvals,
        register=CustomerScopedRegister(sources.register, customer_id),
        fabric=sources.fabric,
        observer=sources.observer,
        arm=sources.arm,
        inventory=sources.inventory,
    )
    return _register(registry, "deploy", connector)


async def _register_entries(
    registry: WriteTargetRegistry,
    entries: Sequence[WriteTargetEntry],
    settings: Settings,
    customer_id: str | None,
    lifetime: ClientLifetime,
    sources: WriteTargetSources,
    seams: WriteTargetSeams,
    credential: Callable[[], AsyncTokenCredential],
) -> None:
    """Build and register every enabled stored entry; one that cannot be built is skipped with
    a reason code (never registered as advisory) and the rest still register."""
    for entry in entries:
        if not entry.enabled:
            continue
        label = f"stored:{entry.target_kind}"
        if entry.target_kind == "foundry":
            match = _FOUNDRY_ACCOUNT_ID.fullmatch(entry.resource_id)
            if match is None:
                _skipped(label, "foundry_config_invalid")
                continue
            # The stored entry has no region; the Models - List read needs one (env fallback).
            location = FoundryWriteSettings().location
            foundry = FoundryWriteSettings(
                enabled=True,
                subscription_id=match["sub"],
                resource_group=match["rg"],
                account=match["account"],
                location=location,
            )
            connector = await _foundry_target(foundry, settings, lifetime, seams, credential)
            if connector is not None:
                _register(registry, label, connector)
        elif entry.target_kind == "apim":
            await _register_apim_entry(
                registry, entry, label, settings, customer_id, lifetime, sources, seams, credential
            )
        else:
            _skipped(label, "write_target_unsupported")


async def _register_apim_entry(
    registry: WriteTargetRegistry,
    entry: WriteTargetEntry,
    label: str,
    settings: Settings,
    customer_id: str | None,
    lifetime: ClientLifetime,
    sources: WriteTargetSources,
    seams: WriteTargetSeams,
    credential: Callable[[], AsyncTokenCredential],
) -> None:
    store = sources.gateway_store
    finder = getattr(store, "find_by_arm_resource_id", None)
    if customer_id is None:
        _skipped(label, "customer_id_missing")
        return
    if store is None or finder is None:
        _skipped(label, "gateway_store_unconfigured")
        return
    registration = await finder(customer_id, entry.resource_id)
    if registration is None:
        _skipped(label, "gateway_not_registered")
        return
    domain = registration.domain_id
    if registry.holds(APIM_GATEWAY_CONNECTOR, domain):
        _skipped(label, "write_target_duplicate_domain")
        return
    apim = ApimWriteSettings(enabled=True, gateway_id=registration.id, domain_id=domain)
    connector = await _apim_target(
        apim, settings, customer_id, lifetime, sources, seams, credential
    )
    if connector is not None:
        _register(registry, label, connector, target_key=domain)


async def register_write_targets(
    registry: WriteTargetRegistry,
    *,
    settings: Settings,
    customer_id: str | None,
    lifetime: ClientLifetime,
    foundry: FoundryWriteSettings,
    apim: ApimWriteSettings,
    sources: WriteTargetSources | None = None,
    seams: WriteTargetSeams | None = None,
    deploy: DeployWriteSettings | None = None,
    entries: Sequence[WriteTargetEntry] | None = None,
    platform_control: PlatformControlStores | None = None,
) -> tuple[str, ...]:
    """Register the configured write connectors into ``registry``; returns its names.

    ``entries`` (PRP-54, stored ``write_targets``; ``None`` or empty = env path) replaces
    ``foundry`` and ``apim``: each enabled entry is built by the same factories and registered
    under its domain (``_register_entries``).

    ``platform_control`` (PRP-108): the caller's own platform-control stores (the worker builds
    Cosmos ones in ``build_actions``; the API passes its own). Given, the ``platform-control``
    connector is registered unless ``NS_PLATFORM_CONTROL_ENABLED=false``; ``None`` registers
    nothing and the five governance kinds stay advisory.

    Foundry first, then APIM, then deploy, then platform-control (deterministic; ``deploy``
    None = off). Disabled targets are silent; enabled ones that cannot be registered are
    skipped with a logged reason.
    Infrastructure errors from a factory (ARM or the gateway registry unreachable) propagate:
    the worker supervisor retries the role, and the API startup hook logs them and leaves the
    registry without that target.
    """
    seams = seams or WriteTargetSeams()
    sources = sources or WriteTargetSources()
    lazy = _LazyCredential(settings, lifetime)
    if entries:
        await _register_entries(
            registry, entries, settings, customer_id, lifetime, sources, seams, lazy.get
        )
    else:
        connector = await _foundry_target(foundry, settings, lifetime, seams, lazy.get)
        if connector is not None:
            _register(registry, "foundry", connector)
        connector = await _apim_target(
            apim, settings, customer_id, lifetime, sources, seams, lazy.get
        )
        if connector is not None:
            _register(registry, "apim", connector)
    if deploy is not None:
        register_deploy_target(
            registry,
            settings=settings,
            customer_id=customer_id,
            deploy=deploy,
            sources=sources.deploy,
        )
    if platform_control is not None:
        # Lazy: worker role modules importing each other at module level trip CodeQL
        # py/unsafe-cyclic-import.
        from neurosphere_workers.actions.platform_control import (
            load_platform_control_settings,
            register_platform_control_target,
        )

        try:
            platform_settings = load_platform_control_settings()
        except ValueError:
            _skipped("platform_control", "platform_control_settings_invalid")
        else:
            register_platform_control_target(registry, platform_control, settings=platform_settings)
    # PRP-121: lineage push-back (off by default; no Unity transport is verified yet, so an
    # enabled deployment logs unity_lineage_rest_unverified and lineage_push stays advisory).
    from neurosphere_workers.actions.lineage_push import build_lineage_push_targets

    build_lineage_push_targets(registry, cloud=settings.cloud_profile.cloud.value)
    # PRP-133: GitHub Issues for ticket_create (off by default, NS_TICKETS_GITHUB_*; Commercial
    # only). The token is a Key Vault reference read per call by the workload identity; the API
    # registers the same connector but only dry-runs, which never reads it. Lazy imports.
    from neurosphere_connector_github_issues import build_ticket_targets

    from neurosphere_workers.connector_config.keyvault import (
        KeyVaultSecretReader,
        default_vault_token_provider,
    )

    ticket_cloud = settings.cloud_profile.cloud
    build_ticket_targets(
        registry,
        cloud=ticket_cloud.value,
        secret_reader=KeyVaultSecretReader(
            cloud=ticket_cloud, token_provider=default_vault_token_provider(ticket_cloud)
        ),
    )
    return registry.names()


# --------------------------------------------------------------------------------------------

BUILDERS: Final[Mapping[str, RoleBuilder]] = {
    "ingestion": build_ingestion,
    "projections": build_projections,
    "aggregates": build_aggregates,
    "actions": build_actions,
    "hitl_timers": build_hitl_timers,
    "lifecycle": build_lifecycle,
    "recommendations": build_recommendations,
    "evaluation": build_evaluation,
    "gateway_poll": build_gateway_poll,
    "foundry_discovery": build_foundry_discovery,
    "billing_export": build_billing_export,
    "detections": build_detections,
    "azure_monitor_ai": build_azure_monitor_ai,
    "policy_eval": build_policy_eval,
    "notifications": build_notifications,
    "connector_runner": build_connector_runner,
    "budget_eval": build_budget_eval,
    "alerting": build_alerting,
    "attestation": build_attestation,
}


def role_factories(
    cfg: RuntimeConfig,
    roles: tuple[str, ...],
    builders: Mapping[str, RoleBuilder] = BUILDERS,
) -> dict[str, RoleFactory]:
    """One supervisor factory per role, bound to ``cfg``."""
    return {
        name: partial(_refusing, builders[name], cfg, _ROLE_PORTS.get(name, ())) for name in roles
    }


#: What a platform must offer for a role whose builder module is not the runtime's, checked here
#: BEFORE the builder runs so a platform without it refuses without reaching that module:
#: ``detections`` builds Azure clients of its own, ``policy_eval`` needs its stores and
#: ``notifications`` reads channel credentials from Key Vault.
_ROLE_PORTS: Final[Mapping[str, tuple[AnyPort, ...]]] = {
    "detections": (WorkerPortName.documents, WorkerPortName.azure_workload_identity),
    "policy_eval": (WorkerPortName.policy_eval_backends,),
    "notifications": (WorkerPortName.azure_workload_identity,),
    # PRP-90: these read settings before they reach the store they miss off Azure (PRP-91).
    "actions": (WorkerPortName.action_stores,),
    "hitl_timers": (WorkerPortName.hitl_stores,),
    "recommendations": (WorkerPortName.recommendation_store,),
    "evaluation": (WorkerPortName.evaluation_store,),
    "attestation": (WorkerPortName.hitl_stores,),
}


async def _refusing(
    builder: RoleBuilder,
    cfg: RuntimeConfig,
    ports: tuple[AnyPort, ...],
    lifetime: ClientLifetime,
) -> RoleRunnable:
    """Run builder; a platform with no backend for a port ends the role as a config failure.

    PortUnavailableError becomes a RoleConfigError (reason platform_backend_missing):
    the supervisor reports the role failed once, with a structured worker.role_config
    log line, instead of restarting a role that can never build.
    """
    try:
        for port in ports:
            _require_backend(cfg, port)
        return await builder(cfg, lifetime)
    except PortUnavailableError as exc:
        raise PlatformBackendMissingError(exc.reason or "platform_backend_missing") from None
