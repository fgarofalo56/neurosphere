"""The workers' Azure provider (PRP-88 item 6a): the ONE worker module that builds Azure clients.

It holds the construction that used to live in ``runtime/factories.py`` and
``ingestion/wiring.py`` for the roles rewired onto the backend seam: the shared Cosmos client, the
sync Cosmos client for price snapshots, blob containers (as :class:`AzureBlobObjectStore` per
purpose), the Event Hubs consumer with its checkpoint store, and the Cosmos stores of the
ingestion, projections, aggregates and lifecycle roles.

Every client is still built by the same functions as before (``create_cosmos_client``,
``create_eventhub_consumer``, ``create_checkpoint_store``, the blob ``ContainerClient`` and the
sync Cosmos client), so the worker composition snapshot is unchanged. ``backends`` (neutral)
loads this module by name; this module imports ``backends``, never the reverse.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, Final

from azure.core.exceptions import ResourceExistsError
from azure.cosmos import CosmosClient as SyncCosmosClient
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from azure.identity import DefaultAzureCredential as SyncDefaultAzureCredential
from azure.identity.aio import DefaultAzureCredential
from azure.storage.blob.aio import ContainerClient
from neurosphere_connector_azure_billing import AzureBillingConnector, AzureBlobExportSource
from neurosphere_core.actions.cosmos_store import CosmosExecutionControl, CosmosIntentStore
from neurosphere_core.admin import CosmosAdminConfigRepository
from neurosphere_core.admin.estate.cosmos import (
    DEFAULT_STATUS_CONTAINER,
    DEFAULT_USAGE_CONTAINER,
    CosmosConnectorStatusRepository,
    CosmosUsageReportRepository,
)
from neurosphere_core.aggregates.cosmos import CosmosAggregateStore
from neurosphere_core.audit.cosmos_store import CosmosAuditStore
from neurosphere_core.auth.revocation import CosmosRevocationStore
from neurosphere_core.auth.scope import CosmosPolicyRepository
from neurosphere_core.catalog.lifecycle_delete import CatalogLifecycleBackend
from neurosphere_core.catalog.partitioning import PartitionKeyShape
from neurosphere_core.catalog.repo.cosmos import CosmosCatalogRepository
from neurosphere_core.catalog.review_queue_cosmos import CosmosReviewQueue
from neurosphere_core.clients import (
    ClientLifetime,
    blob_account_url,
    create_checkpoint_store,
    create_cosmos_client,
    create_eventhub_consumer,
    translating,
)
from neurosphere_core.clients.factories import (
    ENV_BLOB_CONNECTION_STRING,
    ENV_COSMOS_ENDPOINT,
    ENV_COSMOS_KEY,
)
from neurosphere_core.cloud import Settings
from neurosphere_core.errors import InvalidSchemaError, ValidationIssue
from neurosphere_core.evaluation.cosmos_store import CosmosEvaluationStore
from neurosphere_core.gateway import CosmosGatewayStore, create_gateway_container
from neurosphere_core.hitl_cosmos.store import CosmosDecisionStore, CosmosHitlStore
from neurosphere_core.interactions import BlobInteractionContent, CosmosInteractionIndex
from neurosphere_core.ledger.cosmos import CosmosLedgerStore
from neurosphere_core.ledger.lifecycle_delete import LedgerLifecycleBackend
from neurosphere_core.lifecycle.cosmos import (
    CosmosHoldRegistry,
    CosmosMappingStore,
    CosmosRequestQueue,
)
from neurosphere_core.lifecycle.jobs import CosmosJobStore
from neurosphere_core.notifications.cosmos_store import CosmosOutboxStore as CosmosOutboxRows
from neurosphere_core.platform import azure as core_azure
from neurosphere_core.platform.azure.context import AzureBackendContext
from neurosphere_core.platform.azure.objectstore import AzureBlobObjectStore
from neurosphere_core.platform.registry import BackendContext, PortName
from neurosphere_core.platform.target import DeploymentTarget
from neurosphere_core.pricing.cosmos_store import CosmosPriceSnapshotStore
from neurosphere_core.pricing.models import PriceSnapshot
from neurosphere_core.recommendations.cosmos_store import CosmosRecommendationStore
from neurosphere_core.search.azure import azure_search_capability
from neurosphere_core.search.azure.client import create_search_client
from neurosphere_core.stores import DEFAULT_DATABASE, ensure_local_containers

from neurosphere_workers.archive.settings import ArchiveSettings
from neurosphere_workers.ingestion.azure_monitor_ai import AzureMonitorAiPoller
from neurosphere_workers.ingestion.cosmos_stores import (
    CosmosAcceptedMarkerStore,
    CosmosWatermarkStore,
    ensure_containers,
)
from neurosphere_workers.projections.catalog.quarantine_cosmos import CosmosCandidateQuarantine
from neurosphere_workers.projections.outbox import CosmosCheckpointStore, OutboxReader
from neurosphere_workers.projections.outbox.cosmos_stores import CosmosOutboxStore
from neurosphere_workers.publication import CosmosApplyRecordLookup
from neurosphere_workers.quarantine import QuarantineSettings
from neurosphere_workers.runtime.backends import (
    OBJECT_PURPOSES,
    IngestionStores,
    PipelineConstructors,
    PlatformControlBackends,
    PolicyEvalBackends,
    WorkerBackendRegistry,
    WorkerPortName,
    check_options,
)
from neurosphere_workers.runtime.checkpoint_cosmos import CosmosRuntimeCheckpointStore
from neurosphere_workers.runtime.roles import RoleConfigError

__all__ = [
    "AzureWorkerRuntime",
    "ensure_blob_container",
    "ensure_cosmos_containers",
    "register",
]

logger = logging.getLogger("neurosphere.workers.runtime")

_OUTBOX_CHECKPOINT_CONTAINER: Final = "outbox-checkpoints"
_OUTBOX_CONTAINER: Final = "outbox"
_CATALOG_CONTAINER: Final = "catalog"
_AGGREGATES_CONTAINER: Final = "aggregates"
_LEDGER_CONTAINER: Final = "cost-ledger"
_AUDIT_CONTAINER: Final = "audit"
_AUDIT_TAIL_CONTAINER: Final = "audit_tail"
_LOCAL_COSMOS_DEFAULT: Final = "http://localhost:8081"
_ENV_INTERACTION_CONTAINER: Final = "NS_INTERACTION_CONTENT_CONTAINER"
_ENV_INTERACTION_ACCOUNT: Final = "NS_INTERACTION_CONTENT_STORAGE_ACCOUNT"


def _config_error(pointer: str, detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(detail, errors=[ValidationIssue(pointer, detail)], reason="config")


class AzureWorkerRuntime:
    """Builds the Azure ``BackendContext`` of one port call."""

    def backend_context(
        self,
        settings: Settings,
        *,
        lifetime: ClientLifetime | None,
        documents: Any,
        database: str | None,
        options: Mapping[str, Any],
    ) -> AzureBackendContext:
        def cosmos_client() -> Any:
            if documents is None:
                raise RoleConfigError("cosmos_unconfigured")
            return documents

        return AzureBackendContext(
            settings=settings,
            platform_profile=settings.platform_profile,
            environ=os.environ,
            lifetime=lifetime,
            options=MappingProxyType(dict(options)),
            cosmos_client=cosmos_client,
            database_name=lambda: database or DEFAULT_DATABASE,
        )


# -- containers (moved from ``ingestion/wiring.py``) ---------------------------------------------


async def ensure_blob_container(client: Any, name: str, *, create: bool) -> None:
    """Create (local) or verify (everywhere else) one blob container."""
    if create:
        try:
            await client.create_container()
        except ResourceExistsError:
            return
        return
    if not await client.exists():
        raise _config_error(
            "/container",
            f"blob container '{name}' does not exist; it must be provisioned by IaC",
        )


async def ensure_cosmos_containers(database: Any, names: list[str], *, create: bool) -> None:
    """Create (local) or verify (everywhere else) the Cosmos containers."""
    if create:
        await ensure_containers(database, *names)
        return
    for name in names:
        with translating():
            try:
                await database.get_container_client(name).read()
            except CosmosResourceNotFoundError:
                raise _config_error(
                    "/container",
                    f"cosmos container '{name}' does not exist; it must be provisioned by IaC",
                ) from None


# -- factories ------------------------------------------------------------------------------------


def _azure(ctx: BackendContext) -> AzureBackendContext:
    if not isinstance(ctx, AzureBackendContext):
        raise TypeError("the Azure provider needs an AzureBackendContext")
    return ctx


def _options(ctx: BackendContext, allowed: tuple[str, ...], what: str) -> Mapping[str, Any]:
    options = _azure(ctx).options
    check_options(options, allowed, what)
    return options


def _lifetime(ctx: BackendContext) -> ClientLifetime:
    if ctx.lifetime is None:
        raise TypeError("this port needs a ClientLifetime")
    return ctx.lifetime


async def _documents(ctx: BackendContext) -> Any:
    """The shared Cosmos client; the registry containers are created only when ``NS_ENV=local``.

    ``client_factory`` is the injection seam (default ``create_cosmos_client``): the role
    builders pass their module's name for it, which existing tests replace.
    """
    options = _options(ctx, ("cosmos_account", "client_factory"), "documents")
    make = options.get("client_factory") or create_cosmos_client
    client = make(ctx.settings, lifetime=_lifetime(ctx), account=options.get("cosmos_account"))
    if ctx.settings.env == "local":
        await ensure_local_containers(client, ctx.settings, database=_azure(ctx).database_name())
    return client


def _runtime_checkpoints(ctx: BackendContext) -> object:
    options = _options(ctx, ("customer_id",), "runtime_checkpoints")
    return CosmosRuntimeCheckpointStore(
        _azure(ctx).database().get_container_client(_OUTBOX_CHECKPOINT_CONTAINER),
        customer_id=options["customer_id"],
    )


def _sync_cosmos(ctx: BackendContext, account: str | None, local_endpoint: str) -> Any:
    """The sync client the price snapshot protocol requires (always used off the event loop)."""
    if ctx.settings.env == "local":
        key = os.environ.get(ENV_COSMOS_KEY)
        if not key:
            raise RoleConfigError("cosmos_key_missing")
        endpoint = os.environ.get(ENV_COSMOS_ENDPOINT, local_endpoint)
        return SyncCosmosClient(endpoint, key, enable_endpoint_discovery=False)
    if not account:
        raise RoleConfigError("cosmos_account_missing")
    profile = ctx.settings.cloud_profile
    return SyncCosmosClient(
        profile.cosmos_endpoint(account), SyncDefaultAzureCredential(authority=profile.login_host)
    )


def _price_snapshot_loader(ctx: BackendContext) -> object:
    """An async callable returning every stored snapshot (sync Cosmos store, in a thread)."""
    options = _options(ctx, ("cosmos_account", "local_endpoint"), "price_snapshot_loader")
    account = options.get("cosmos_account")
    database = _azure(ctx).database_name()
    local_endpoint = options.get("local_endpoint") or _LOCAL_COSMOS_DEFAULT

    async def load() -> list[PriceSnapshot]:
        def work() -> list[PriceSnapshot]:
            client = _sync_cosmos(ctx, account, local_endpoint)
            try:
                store = CosmosPriceSnapshotStore.from_client(client, database=database)
                return store.list_snapshots()
            finally:
                close = getattr(client, "close", None)
                if callable(close):
                    close()

        return await asyncio.to_thread(work)

    return load


def _purpose_target(purpose: object) -> tuple[str, str | None, str]:
    """``(container, storage account, reason prefix)`` the ``purpose`` reads or writes."""
    if purpose == "quarantine":
        quarantine = QuarantineSettings()
        return quarantine.container, quarantine.storage_account, "quarantine"
    if purpose in OBJECT_PURPOSES:
        archive = ArchiveSettings()
        return archive.container, archive.storage_account, "archive"
    raise ValueError(f"unknown object store purpose {purpose!r}; expected one of {OBJECT_PURPOSES}")


def _object_store(ctx: BackendContext) -> object:
    """An :class:`AzureBlobObjectStore` over the container the ``purpose`` option names."""
    options = _options(ctx, ("purpose",), "object_store")
    container, account, label = _purpose_target(options.get("purpose"))
    lifetime = _lifetime(ctx)
    settings = ctx.settings
    if settings.env == "local":
        conn = os.environ.get(ENV_BLOB_CONNECTION_STRING)
        if not conn:
            raise RoleConfigError("blob_connection_string_missing")
        client = lifetime.register(ContainerClient.from_connection_string(conn, container))
    else:
        if not account:
            raise RoleConfigError(f"{label}_storage_account_missing")
        credential = lifetime.register(
            DefaultAzureCredential(authority=settings.cloud_profile.login_host)
        )
        url = blob_account_url(settings.cloud_profile, account)
        client = lifetime.register(ContainerClient(url, container, credential=credential))
    return AzureBlobObjectStore(client)


def _event_consumer(ctx: BackendContext) -> object:
    """The Event Hubs consumer client over its blob checkpoint store.

    ``IngestionConsumer`` wraps the SDK client with ``as_event_consumer`` when it runs, so the
    composition keeps the client class (the snapshot golden pins it).
    """
    options = _options(ctx, ("ingestion",), "event_consumer")
    ingestion = options["ingestion"]
    lifetime = _lifetime(ctx)
    checkpoint_store = create_checkpoint_store(
        ctx.settings,
        lifetime=lifetime,
        container=ingestion.checkpoint_container,
        account=ingestion.storage_account,
    )
    return create_eventhub_consumer(
        ctx.settings,
        lifetime=lifetime,
        eventhub_name=ingestion.eventhub_name,
        consumer_group=ingestion.consumer_group,
        namespace=ingestion.eventhubs_namespace,
        checkpoint_store=checkpoint_store,
    )


def _blob_probe(ctx: BackendContext) -> object:
    """A container client used only for the existence check/creation of ``name``."""
    options = _options(ctx, ("container", "account"), "blob_probe")
    name = options["container"]
    account = options.get("account")
    lifetime = _lifetime(ctx)
    settings = ctx.settings
    if settings.env == "local":
        conn = os.environ.get(ENV_BLOB_CONNECTION_STRING)
        if not conn:
            raise _config_error("/connection_string", f"{ENV_BLOB_CONNECTION_STRING} is required")
        return lifetime.register(ContainerClient.from_connection_string(conn, name))
    if not account:
        raise _config_error("/storage_account", "storage account is required")
    credential = lifetime.register(
        DefaultAzureCredential(authority=settings.cloud_profile.login_host)
    )
    url = blob_account_url(settings.cloud_profile, account)
    return lifetime.register(ContainerClient(url, name, credential=credential))


async def _ingestion_stores(ctx: BackendContext) -> IngestionStores:
    """Every sink and store ``build_pipeline_deps`` composes; containers are created only locally.

    Blob and Cosmos containers are created if missing ONLY when ``NS_ENV=local``. Everywhere
    else a missing one is a clear startup error, never a silent create.
    """
    options = _options(
        ctx, ("ingestion", "ledger", "archive", "quarantine", "constructors"), "ingestion_stores"
    )
    ingestion, ledger = options["ingestion"], options["ledger"]
    archive, quarantine = options["archive"], options["quarantine"]
    make: PipelineConstructors = options["constructors"]
    settings = ctx.settings
    lifetime = _lifetime(ctx)
    create = settings.env == "local"

    for name, account in (
        (archive.container, archive.storage_account),
        (quarantine.container, quarantine.storage_account),
        (ingestion.checkpoint_container, ingestion.storage_account),
    ):
        probe = make.blob_probe(settings, name, account, lifetime)
        await ensure_blob_container(probe, name, create=create)

    cosmos = make.create_cosmos_client(
        settings, lifetime=lifetime, account=ingestion.cosmos_account
    )
    if create:
        await cosmos.create_database_if_not_exists(ingestion.cosmos_database)
    database = cosmos.get_database_client(ingestion.cosmos_database)
    names = [
        ingestion.markers_container,
        ingestion.watermarks_container,
        ledger.ledger_container,
        ledger.outbox_container,
        ledger.checkpoint_container,
    ]
    await ensure_cosmos_containers(database, names, create=create)

    return IngestionStores(
        ledger_store=CosmosLedgerStore(database.get_container_client(ledger.ledger_container)),
        outbox_store=CosmosOutboxStore(database.get_container_client(ledger.outbox_container)),
        quarantine=make.quarantine_sink(
            make.create_quarantine_container(settings, lifetime=lifetime, quarantine=quarantine)
        ),
        archive=make.create_archive_sink(settings, archive, lifetime=lifetime),
        markers=CosmosAcceptedMarkerStore(
            database.get_container_client(ingestion.markers_container)
        ),
        watermarks=CosmosWatermarkStore(
            database.get_container_client(ingestion.watermarks_container)
        ),
    )


def _lifecycle_stores(ctx: BackendContext) -> object:
    """``(jobs, holds, queue, mappings)`` for one customer, over the shared Cosmos client."""
    options = _options(ctx, ("customer_id",), "lifecycle_stores")
    azure = _azure(ctx)
    client = azure.cosmos_client()
    database = azure.database_name()
    customer = options["customer_id"]
    return (
        CosmosJobStore.from_client(client, database=database, customer_id=customer),
        CosmosHoldRegistry.from_client(client, database=database, customer_id=customer),
        CosmosRequestQueue.from_client(client, database=database, customer_id=customer),
        CosmosMappingStore.from_client(client, database=database, customer_id=customer),
    )


def _interaction_backends(ctx: BackendContext) -> object:
    """The interaction index and content backends, both or neither (PRP-103 item 7).

    Configured by ``NS_INTERACTION_CONTENT_CONTAINER`` (unset: no interaction target, silently,
    as before). Set but unusable (no Azurite connection string locally, no
    ``NS_INTERACTION_CONTENT_STORAGE_ACCOUNT`` elsewhere) is a partial configuration: logged,
    and neither backend is returned, so the ``interaction_content`` target is left out and a
    request for it fails closed as ``unknown_target``. Blob access is the archive's: the local
    connection string, else managed or workload identity, never a key.
    """
    _options(ctx, (), "interaction_backends")
    container = os.environ.get(_ENV_INTERACTION_CONTAINER, "").strip()
    if not container:
        return None, None
    lifetime = _lifetime(ctx)
    settings = ctx.settings
    try:
        if settings.env == "local":
            conn = os.environ.get(ENV_BLOB_CONNECTION_STRING)
            if not conn:
                raise RoleConfigError("blob_connection_string_missing")
            blobs = ContainerClient.from_connection_string(conn, container)
        else:
            account = os.environ.get(_ENV_INTERACTION_ACCOUNT, "").strip()
            if not account:
                raise RoleConfigError("interaction_storage_account_missing")
            credential = lifetime.register(
                DefaultAzureCredential(authority=settings.cloud_profile.login_host)
            )
            url = blob_account_url(settings.cloud_profile, account)
            blobs = ContainerClient(url, container, credential=credential)
    except RoleConfigError as exc:
        logger.warning(
            "lifecycle interaction target not registered",
            extra={"event": "worker.lifecycle_interaction_off", "reason": exc.reason},
        )
        return None, None
    azure = _azure(ctx)
    content = BlobInteractionContent(
        lifetime.register(blobs),  # type: ignore[arg-type]
        settings=settings,
    )
    index = CosmosInteractionIndex.from_client(
        azure.cosmos_client(), database=azure.database_name()
    )
    return index, content


# -- document stores of the remaining roles (item 6b) --------------------------------------------


def _outbox_reader(db: Any) -> OutboxReader:
    return OutboxReader(
        CosmosOutboxStore(db.get_container_client(_OUTBOX_CONTAINER)),
        CosmosCheckpointStore(db.get_container_client(_OUTBOX_CHECKPOINT_CONTAINER)),
    )


def _outbox_reader_port(ctx: BackendContext) -> object:
    options = _options(ctx, ("db",), "outbox_reader")
    return _outbox_reader(options["db"])


def _aggregate_stores(ctx: BackendContext) -> object:
    options = _options(ctx, ("db",), "aggregate_stores")
    db = options["db"]
    return (
        CosmosAggregateStore(db.get_container_client(_AGGREGATES_CONTAINER)),
        CosmosLedgerStore(db.get_container_client(_LEDGER_CONTAINER)),
    )


def _estate_stores(ctx: BackendContext) -> object:
    """``(lease store, status repository, usage repository)`` of ``connector_runner`` (PRP-117).

    Option ``db`` (required): the database handle, as the neighbouring container ports take it.
    The lease store and the status repository share the ``connector_status`` container (a status
    write is one batch with the lease check); the usage repository writes ``estate_usage`` and
    reads the same lease documents for its fence.
    """
    options = _options(ctx, ("db",), "estate_stores")
    db = options["db"]
    statuses = CosmosConnectorStatusRepository(db.get_container_client(DEFAULT_STATUS_CONTAINER))
    usage = CosmosUsageReportRepository(
        db.get_container_client(DEFAULT_USAGE_CONTAINER), statuses.leases
    )
    return (statuses.leases, statuses, usage)


def _catalog_store(ctx: BackendContext) -> object:
    options = _options(ctx, ("db",), "catalog_store")
    return CosmosCatalogRepository(options["db"].get_container_client(_CATALOG_CONTAINER))


def _projection_stores(ctx: BackendContext) -> object:
    _options(ctx, (), "projection_stores")
    azure = _azure(ctx)
    client, database = azure.cosmos_client(), azure.database_name()
    return (
        CosmosReviewQueue.from_client(client, database=database),
        CosmosCandidateQuarantine.from_client(client, database=database),
    )


def _audit_chain(ctx: BackendContext) -> object:
    _options(ctx, (), "audit_chain")
    azure = _azure(ctx)
    return CosmosAuditStore.from_client(
        azure.cosmos_client(),
        database=azure.database_name(),
        container=_AUDIT_CONTAINER,
        tail_container=_AUDIT_TAIL_CONTAINER,
    )


def _hitl_stores(ctx: BackendContext) -> object:
    _options(ctx, (), "hitl_stores")
    azure = _azure(ctx)
    client, database = azure.cosmos_client(), azure.database_name()
    return (
        CosmosHitlStore.from_client(client, database=database),
        CosmosDecisionStore.from_client(client, database=database),
    )


def _action_stores(ctx: BackendContext) -> object:
    _options(ctx, (), "action_stores")
    azure = _azure(ctx)
    client, database = azure.cosmos_client(), azure.database_name()
    return (
        CosmosIntentStore.from_client(client, database=database),
        CosmosExecutionControl.from_client(client, database=database),
    )


async def _gateway_store(ctx: BackendContext) -> object:
    """The gateway registry; its container is created first only when ``create`` is true."""
    options = _options(ctx, ("db", "create"), "gateway_store")
    if options.get("create"):
        await create_gateway_container(options["db"])
    azure = _azure(ctx)
    return CosmosGatewayStore.from_client(azure.cosmos_client(), database=azure.database_name())


def _apim_records(ctx: BackendContext) -> object:
    """``records_for(registration)``: the APIM apply-record store of one gateway."""
    _options(ctx, (), "apim_records")
    from neurosphere_workers.actions.apim import apim_record_store

    azure = _azure(ctx)
    client, database = azure.cosmos_client(), azure.database_name()

    def records_for(registration: Any) -> Any:
        return apim_record_store(client, database=database, registration=registration)

    return records_for


def _apply_records(ctx: BackendContext) -> object:
    _options(ctx, (), "apply_records")
    azure = _azure(ctx)
    return CosmosApplyRecordLookup(azure.cosmos_client(), database=azure.database_name())


def _recommendation_store(ctx: BackendContext) -> object:
    _options(ctx, (), "recommendation_store")
    azure = _azure(ctx)
    return CosmosRecommendationStore.from_client(
        azure.cosmos_client(), database=azure.database_name()
    )


def _evaluation_store(ctx: BackendContext) -> object:
    _options(ctx, (), "evaluation_store")
    azure = _azure(ctx)
    return CosmosEvaluationStore.from_client(azure.cosmos_client(), database=azure.database_name())


def _admin_config(ctx: BackendContext) -> object:
    """The stored-settings repository: over the shared client, else over a client of its own."""
    options = _options(ctx, ("shared", "cosmos_account", "cloud", "client_factory"), "admin_config")
    azure = _azure(ctx)
    if options.get("shared"):
        client = azure.cosmos_client()
    else:
        make = options.get("client_factory") or create_cosmos_client
        client = make(ctx.settings, lifetime=_lifetime(ctx), account=options.get("cosmos_account"))
    named = {"cloud": options["cloud"]} if "cloud" in options else {}
    return CosmosAdminConfigRepository.from_client(client, database=azure.database_name(), **named)


def _platform_control_backends(ctx: BackendContext) -> object:
    """The Cosmos stores of the ``platform-control`` write target (PRP-108)."""
    options = _options(ctx, ("db", "cloud"), "platform_control_backends")
    from neurosphere_core.actions.platform_control import CosmosPriorStateStore
    from neurosphere_core.governance.policy import (
        CosmosBindingStore,
        CosmosPolicyDefinitionStore,
        CosmosViolationStore,
    )
    from neurosphere_core.interactions import (
        DEFAULT_CAPTURE_POLICY_CONTAINER,
        CosmosCapturePolicyStore,
    )

    azure = _azure(ctx)
    client, database, db = azure.cosmos_client(), azure.database_name(), options["db"]
    return PlatformControlBackends(
        policies=CosmosPolicyDefinitionStore.from_client(client, database=database),
        bindings=CosmosBindingStore(
            CosmosAdminConfigRepository.from_client(
                client, database=database, cloud=options["cloud"]
            )
        ),
        capture_policies=CosmosCapturePolicyStore.from_client(
            client, database=database, container=DEFAULT_CAPTURE_POLICY_CONTAINER
        ),
        snapshots=CosmosPriorStateStore.from_client(client, database=database),
        violations=CosmosViolationStore.from_client(client, database=database),
        catalog=CosmosCatalogRepository(db.get_container_client(_CATALOG_CONTAINER)),
        metrics=CosmosAggregateStore(db.get_container_client(_AGGREGATES_CONTAINER)),
    )


def _own_documents(ctx: BackendContext) -> object:
    """A Cosmos client of the caller's own, from the factory the caller's module names."""
    options = _options(ctx, ("cosmos_account", "client_factory"), "own_documents")
    make = options.get("client_factory") or create_cosmos_client
    return make(ctx.settings, lifetime=_lifetime(ctx), account=options.get("cosmos_account"))


def _notification_outbox(ctx: BackendContext) -> object:
    _options(ctx, (), "notification_outbox")
    azure = _azure(ctx)
    return CosmosOutboxRows.from_client(azure.cosmos_client(), database=azure.database_name())


def _interaction_index(ctx: BackendContext) -> object:
    _options(ctx, (), "interaction_index")
    azure = _azure(ctx)
    return CosmosInteractionIndex.from_client(azure.cosmos_client(), database=azure.database_name())


def _lifecycle_documents(ctx: BackendContext) -> object:
    options = _options(ctx, ("db", "cloud", "customer_id"), "lifecycle_documents")
    db = options["db"]
    return (
        CatalogLifecycleBackend(
            db.get_container_client(_CATALOG_CONTAINER),
            shape=PartitionKeyShape.FLAT_DOMAIN,
            cloud=options["cloud"],
            customer_id=options["customer_id"],
        ),
        LedgerLifecycleBackend(
            db.get_container_client(_LEDGER_CONTAINER), customer_id=options["customer_id"]
        ),
    )


def _policy_eval_backends(ctx: BackendContext) -> object:
    """The Cosmos stores of the ``policy_eval`` role."""
    options = _options(ctx, ("db", "cloud"), "policy_eval_backends")
    from neurosphere_core.governance.policy import (
        CosmosBindingStore,
        CosmosEvaluationStatusStore,
        CosmosExceptionStore,
        CosmosPolicyDefinitionStore,
        CosmosViolationStore,
    )

    azure = _azure(ctx)
    client, database, db = azure.cosmos_client(), azure.database_name(), options["db"]
    return PolicyEvalBackends(
        catalog=CosmosCatalogRepository(db.get_container_client(_CATALOG_CONTAINER)),
        policies=CosmosPolicyDefinitionStore.from_client(client, database=database),
        statuses=CosmosEvaluationStatusStore.from_client(client, database=database),
        violations=CosmosViolationStore.from_client(client, database=database),
        exceptions=CosmosExceptionStore.from_client(client, database=database),
        bindings=CosmosBindingStore(
            CosmosAdminConfigRepository.from_client(
                client, database=database, cloud=options["cloud"]
            )
        ),
        metrics=CosmosAggregateStore(db.get_container_client(_AGGREGATES_CONTAINER)),
    )


def _azure_workload_identity(ctx: BackendContext) -> object:
    """A marker port: roles ask ``supports``; building it gives the default credential."""
    _options(ctx, (), "azure_workload_identity")
    return new_credential(ctx.settings.cloud_profile.login_host)


def new_credential(authority: str, **options: Any) -> Any:
    """One aio ``DefaultAzureCredential`` for ``authority`` (the caller registers it for close).

    The one place the workers build the Azure default credential for the runtime wiring
    (write targets, Azure search); ``options`` are the credential's own keywords
    (``managed_identity_client_id``).
    """
    return DefaultAzureCredential(authority=authority, **options)


def new_archive_container(
    settings: Settings,
    archive: ArchiveSettings,
    *,
    lifetime: ClientLifetime,
    credential: Any | None = None,
) -> Any:
    """The archive ``ContainerClient`` (moved from ``archive/factory.create_archive_sink``).

    A connection string only when ``NS_ENV=local``; managed identity everywhere else. The caller
    registers the client with the lifetime.
    """
    if settings.env == "local":
        conn = os.environ.get(ENV_BLOB_CONNECTION_STRING)
        if not conn:
            raise _config_error("/connection_string", f"{ENV_BLOB_CONNECTION_STRING} is required")
        return ContainerClient.from_connection_string(conn, archive.container)
    if not archive.storage_account:
        raise _config_error("/storage_account", "NS_ARCHIVE_STORAGE_ACCOUNT is required")
    if credential is None:
        credential = lifetime.register(
            DefaultAzureCredential(authority=settings.cloud_profile.login_host)
        )
    url = blob_account_url(settings.cloud_profile, archive.storage_account)
    return ContainerClient(url, archive.container, credential=credential)


def new_quarantine_container(
    settings: Settings,
    quarantine: QuarantineSettings,
    *,
    lifetime: ClientLifetime,
    credential: Any | None = None,
    connection_string: str | None = None,
) -> Any:
    """The quarantine ``ContainerClient`` (moved from ``quarantine/blob``); keys only when local."""
    if settings.env == "local":
        conn = connection_string or os.environ.get(ENV_BLOB_CONNECTION_STRING)
        if not conn:
            raise InvalidSchemaError(
                f"{ENV_BLOB_CONNECTION_STRING} is required",
                errors=[ValidationIssue("/connection_string", "required")],
                reason="config",
            )
        return ContainerClient.from_connection_string(conn, quarantine.container)
    if connection_string is not None:
        raise InvalidSchemaError(
            "connection_string is only allowed when NS_ENV=local; use managed identity",
            errors=[ValidationIssue("/connection_string", "local only")],
            reason="config",
        )
    if not quarantine.storage_account:
        raise InvalidSchemaError(
            "storage account is required",
            errors=[ValidationIssue("/storage_account", "required")],
            reason="config",
        )
    cred = credential or lifetime.register(
        DefaultAzureCredential(authority=settings.cloud_profile.login_host)
    )
    return ContainerClient(
        blob_account_url(settings.cloud_profile, quarantine.storage_account),
        quarantine.container,
        credential=cred,
    )


def search_capability(cloud: str, region: str) -> Any:
    """The Azure AI Search capability of ``region`` (the worker's search write-through gate)."""
    return azure_search_capability(cloud, region)


def new_search_client(profile: Any, *, service: str, index_name: str, credential: Any) -> Any:
    """The Azure AI Search ``SearchClient`` (upload/delete slice); the caller registers it."""
    return create_search_client(
        profile, service=service, index_name=index_name, credential=credential
    )


def _policy_stack_stores(ctx: BackendContext) -> object:
    """``(policy repository, revocation store)`` over the shared Cosmos client."""
    options = _options(
        ctx,
        ("policy_container", "revocation_container", "retention_seconds"),
        "policy_stack_stores",
    )
    azure = _azure(ctx)
    client, database = azure.cosmos_client(), azure.database_name()
    policy = CosmosPolicyRepository(
        client, database=database, container=options["policy_container"]
    )
    revocation = CosmosRevocationStore.from_client(
        client,
        database=database,
        container=options["revocation_container"],
        retention_seconds=options["retention_seconds"],
    )
    return policy, revocation


def _billing_reader(ctx: BackendContext) -> object:
    """The Azure billing export reader (credential and blob source registered for close)."""
    options = _options(ctx, ("export",), "billing_reader")
    export = options["export"]
    lifetime = _lifetime(ctx)
    identity_options: dict[str, Any] = {}
    client_id = getattr(export, "managed_identity_client_id", None)
    if client_id is not None:
        # A stored config may pin a user-assigned identity for the blob read.
        identity_options["managed_identity_client_id"] = client_id
    credential = lifetime.register(
        DefaultAzureCredential(authority=ctx.settings.cloud_profile.login_host, **identity_options)
    )
    source = lifetime.register(
        AzureBlobExportSource(
            account_url=export.storage_account_url,
            container=export.container,
            manifest_blob=export.manifest_blob,
            export_folder=export.export_folder,
            credential=credential,
        )
    )
    return AzureBillingConnector(
        source=source,
        basis=export.basis,
        amount_kind="invoiced",
        meter_categories=export.meter_category_set,
    )


def _azure_monitor_poller(ctx: BackendContext) -> object:
    """The Azure Monitor GenAI poller (Azure by nature: the workspaces are Log Analytics)."""
    options = _options(
        ctx,
        (
            "ingest",
            "checkpoints",
            "poller_settings",
            "customer_id",
            "domain_id",
            "cloud",
            "connector_factory",
        ),
        "azure_monitor_poller",
    )
    # ``settings`` is the port's own positional parameter, so the poller's settings travel as
    # ``poller_settings``.
    return AzureMonitorAiPoller(
        ingest=options["ingest"],
        checkpoints=options["checkpoints"],
        settings=options["poller_settings"],
        customer_id=options["customer_id"],
        domain_id=options["domain_id"],
        cloud=options["cloud"],
        connector_factory=options["connector_factory"],
    )


def register(registry: WorkerBackendRegistry) -> None:
    """Register the core Azure ports and the worker ports for ``DeploymentTarget.AZURE``."""
    core_azure.register(registry)
    target = DeploymentTarget.AZURE
    registry.register(target, PortName.event_consumer, _event_consumer)
    registry.register(target, PortName.object_store, _object_store)
    registry.register(target, WorkerPortName.documents, _documents)
    registry.register(target, WorkerPortName.runtime_checkpoints, _runtime_checkpoints)
    registry.register(target, WorkerPortName.ingestion_stores, _ingestion_stores)
    registry.register(target, WorkerPortName.blob_probe, _blob_probe)
    registry.register(target, WorkerPortName.price_snapshot_loader, _price_snapshot_loader)
    registry.register(target, WorkerPortName.lifecycle_stores, _lifecycle_stores)
    registry.register(target, WorkerPortName.interaction_backends, _interaction_backends)
    registry.register(target, WorkerPortName.aggregate_stores, _aggregate_stores)
    registry.register(target, WorkerPortName.outbox_reader, _outbox_reader_port)
    registry.register(target, WorkerPortName.catalog_store, _catalog_store)
    registry.register(target, WorkerPortName.projection_stores, _projection_stores)
    registry.register(target, WorkerPortName.audit_chain, _audit_chain)
    registry.register(target, WorkerPortName.hitl_stores, _hitl_stores)
    registry.register(target, WorkerPortName.action_stores, _action_stores)
    registry.register(target, WorkerPortName.gateway_store, _gateway_store)
    registry.register(target, WorkerPortName.apim_records, _apim_records)
    registry.register(target, WorkerPortName.platform_control_backends, _platform_control_backends)
    registry.register(target, WorkerPortName.apply_records, _apply_records)
    registry.register(target, WorkerPortName.recommendation_store, _recommendation_store)
    registry.register(target, WorkerPortName.evaluation_store, _evaluation_store)
    registry.register(target, WorkerPortName.admin_config, _admin_config)
    registry.register(target, WorkerPortName.policy_stack_stores, _policy_stack_stores)
    registry.register(target, WorkerPortName.billing_reader, _billing_reader)
    registry.register(target, WorkerPortName.azure_monitor_poller, _azure_monitor_poller)
    registry.register(target, WorkerPortName.estate_stores, _estate_stores)
    registry.register(target, WorkerPortName.own_documents, _own_documents)
    registry.register(target, WorkerPortName.notification_outbox, _notification_outbox)
    registry.register(target, WorkerPortName.interaction_index, _interaction_index)
    registry.register(target, WorkerPortName.lifecycle_documents, _lifecycle_documents)
    registry.register(target, WorkerPortName.policy_eval_backends, _policy_eval_backends)
    registry.register(target, WorkerPortName.azure_workload_identity, _azure_workload_identity)
