"""Backend selection for the workers (PRP-88 item 6a): the worker twin of the API seam.

``select_worker_backends(settings)`` returns the ``WorkerBackends`` of the active ``NS_PLATFORM``:

* ``azure`` (the default): the Azure provider's static registrations. Entry points are NEVER
  loaded on this path, so a broken third-party adapter cannot affect an Azure deployment.
* any other target: that target's view of a fresh registry after ``load_entry_points()`` (the
  adapter packages' ``registration.register(registry)``). With nothing registered every port
  raises ``PortUnavailableError`` (``capability_unavailable``, reason ``platform_backend_missing``);
  there is no fallback to Azure.

This module is vendor-neutral: it names no cloud SDK and no Azure module in an ``import``
statement. The Azure provider (``backends_azure``, the one worker module that builds Azure
clients) is loaded by explicit string name, and ``backends_azure`` imports this module, never the
other way round (no import cycle).

Ports are the core ``PortName`` members where one exists (``event_consumer``, ``object_store``,
``catalog_repository``, ``review_queue``...) plus the worker-local :class:`WorkerPortName`. Each
call passes strict per-call ``options``; an unknown key raises ``TypeError``.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType, ModuleType
from typing import TYPE_CHECKING, Any, Final, cast

from neurosphere_core.cloud import Settings
from neurosphere_core.platform.registry import (
    BackendContext,
    BackendFactory,
    BackendRegistry,
    Backends,
    PortName,
)
from neurosphere_core.platform.target import DeploymentTarget

if TYPE_CHECKING:
    from neurosphere_core.clients.lifetime import ClientLifetime

__all__ = [
    "OBJECT_PURPOSES",
    "AnyPort",
    "IngestionStores",
    "PipelineConstructors",
    "PlatformControlBackends",
    "PolicyEvalBackends",
    "WorkerBackendContext",
    "WorkerBackendRegistry",
    "WorkerBackends",
    "WorkerPortName",
    "check_options",
    "provider_module",
    "select_worker_backends",
]

#: The Azure provider, loaded by explicit name (no ``import`` statement names it here).
PROVIDER_MODULE: Final = "neurosphere_workers.runtime.backends_azure"
#: The ``purpose`` values of the ``object_store`` port.
OBJECT_PURPOSES: Final = ("archive", "quarantine", "replay", "lifecycle_archive")


class WorkerPortName(StrEnum):
    """Worker-local ports (no core ``PortName``). Values never equal a core ``PortName`` value."""

    #: Async: the shared document-store client (``documents`` handle of later calls).
    documents = "worker_documents"
    runtime_checkpoints = "worker_runtime_checkpoints"
    #: Async: every sink and store ``build_pipeline_deps`` composes (see :class:`IngestionStores`).
    ingestion_stores = "worker_ingestion_stores"
    #: A blob container client used only to check or create a container (ingestion start-up).
    blob_probe = "worker_blob_probe"
    #: An async callable returning every stored price snapshot (clarification 8).
    price_snapshot_loader = "worker_price_snapshot_loader"
    #: ``(jobs, holds, queue, mappings)`` of the lifecycle role, one customer.
    lifecycle_stores = "worker_lifecycle_stores"
    #: ``(index, content)`` of the lifecycle ``interaction_content`` target, or ``(None, None)``.
    interaction_backends = "worker_interaction_backends"
    #: PRP-88 item 6b. Container-level ports take the database handle as the ``db`` option.
    #: ``(aggregate_store, ledger_store)`` over one database.
    aggregate_stores = "worker_aggregate_stores"
    #: The outbox reader (outbox store plus its checkpoint store) over one database.
    outbox_reader = "worker_outbox_reader"
    #: The catalog repository over one database.
    catalog_store = "worker_catalog_store"
    #: ``(review_queue, quarantine)`` of the catalog projection.
    projection_stores = "worker_projection_stores"
    #: The audit chain store (``AuditRepository`` wraps it).
    audit_chain = "worker_audit_chain"
    #: ``(hitl_store, decision_store)``.
    hitl_stores = "worker_hitl_stores"
    #: ``(intent_store, execution_control)`` of the actions role.
    action_stores = "worker_action_stores"
    #: Async: the gateway registry (the container is created first when ``create`` is true).
    gateway_store = "worker_gateway_store"
    #: A ``records_for(registration)`` factory of APIM apply-record stores.
    apim_records = "worker_apim_records"
    #: The platform-control stores (see :class:`PlatformControlBackends`).
    platform_control_backends = "worker_platform_control_backends"
    #: The apply-record lookup of the publication recorder.
    apply_records = "worker_apply_records"
    recommendation_store = "worker_recommendation_store"
    evaluation_store = "worker_evaluation_store"
    #: The stored-settings repository (own client when ``documents`` is not given).
    admin_config = "worker_admin_config"
    #: PRP-88 item 6c. ``(policy repository, revocation store)`` of the worker identity.
    policy_stack_stores = "worker_policy_stack_stores"
    #: The billing export reader of the ``billing_export`` role (option ``export``).
    billing_reader = "worker_billing_reader"
    #: The Azure Monitor GenAI poller (Azure by nature; refused on every other platform).
    azure_monitor_poller = "worker_azure_monitor_poller"
    #: PRP-117. ``(lease store, status repository, usage repository)`` of ``connector_runner``
    #: over one database (containers ``connector_status`` and ``estate_usage``).
    estate_stores = "worker_estate_stores"
    #: PRP-90. A document client of the caller's own (sync; nothing is provisioned).
    own_documents = "worker_own_documents"
    #: The notification outbox store over ``documents``.
    notification_outbox = "worker_notification_outbox"
    #: The interaction index store over ``documents``.
    interaction_index = "worker_interaction_index"
    #: ``(catalog backend, ledger backend)`` of the lifecycle targets (options ``db``, ``cloud``,
    #: ``customer_id``).
    lifecycle_documents = "worker_lifecycle_documents"
    #: The stores of the ``policy_eval`` role (see :class:`PolicyEvalBackends`).
    policy_eval_backends = "worker_policy_eval_backends"
    #: The platform offers the workload's Azure identity. Roles that read Key Vault, ARM or an
    #: Azure AI project ask for it; only Azure registers it, so they refuse elsewhere.
    azure_workload_identity = "worker_azure_workload_identity"


AnyPort = PortName | WorkerPortName


def check_options(options: Mapping[str, Any], allowed: Collection[str], what: str) -> None:
    """Refuse an option key outside ``allowed``: a misspelt key must never select a default."""
    for key in sorted(options):
        if key not in allowed:
            raise TypeError(f"unknown option {key!r} for {what}; allowed: {sorted(allowed)}")


def _no_options() -> Mapping[str, Any]:
    return MappingProxyType({})


@dataclass(frozen=True, kw_only=True)
class WorkerBackendContext(BackendContext):
    """``BackendContext`` plus per-call ``options`` for a non-Azure target."""

    options: Mapping[str, Any] = field(default_factory=_no_options)
    #: The handle the ``documents`` port returned, when the builder has one.
    documents: Any = None
    database: str | None = None


@dataclass(frozen=True)
class PipelineConstructors:
    """The construction callables ``build_pipeline_deps`` hands the provider.

    ``ingestion.wiring`` fills this from its own module names, so the long-standing seams that
    tests patch on that module (``create_cosmos_client``, the blob probe, the archive and
    quarantine factories) stay the single point of construction.
    """

    create_cosmos_client: Any
    blob_probe: Any
    create_quarantine_container: Any
    quarantine_sink: Any
    create_archive_sink: Any


@dataclass(frozen=True)
class IngestionStores:
    """What the ``ingestion_stores`` port returns; the neutral wiring composes the ledger sink."""

    markers: Any
    watermarks: Any
    ledger_store: Any
    outbox_store: Any
    archive: Any
    quarantine: Any


@dataclass(frozen=True)
class PlatformControlBackends:
    """The stores the ``platform_control_backends`` port returns (neutral wiring composes them)."""

    policies: Any
    bindings: Any
    capture_policies: Any
    snapshots: Any
    violations: Any
    catalog: Any
    metrics: Any


@dataclass(frozen=True)
class PolicyEvalBackends:
    """The stores the ``policy_eval_backends`` port returns (the role composes them)."""

    catalog: Any
    policies: Any
    statuses: Any
    violations: Any
    exceptions: Any
    bindings: Any
    metrics: Any


class WorkerBackendRegistry(BackendRegistry):
    def register(  # type: ignore[override]  # widened: WorkerPortName shares the key space
        self, target: DeploymentTarget, port: AnyPort, factory: BackendFactory
    ) -> None:
        super().register(target, cast(PortName, port), factory)


class WorkerBackends:
    """The active platform's core ``Backends`` view plus the Azure runtime (``None`` off Azure)."""

    def __init__(self, view: Backends, azure: Any | None = None) -> None:
        self._view = view
        self._azure = azure

    @property
    def target(self) -> DeploymentTarget:
        return self._view.target

    @property
    def azure(self) -> Any | None:
        """The Azure provider's runtime (builds the Azure context); ``None`` off Azure."""
        return self._azure

    def supports(self, port: AnyPort) -> bool:
        return self._view.supports(cast(PortName, port))

    def create(self, port: AnyPort, ctx: BackendContext) -> object:
        """Build the port; raises ``PortUnavailableError("platform_backend_missing")``."""
        return self._view.create(cast(PortName, port), ctx)

    def context(
        self,
        settings: Settings,
        *,
        lifetime: ClientLifetime | None = None,
        documents: Any = None,
        database: str | None = None,
        options: Mapping[str, Any],
    ) -> BackendContext:
        frozen = MappingProxyType(dict(options))
        if self._azure is not None:
            return cast(
                BackendContext,
                self._azure.backend_context(
                    settings,
                    lifetime=lifetime,
                    documents=documents,
                    database=database,
                    options=frozen,
                ),
            )
        return WorkerBackendContext(
            settings=settings,
            platform_profile=settings.platform_profile,
            environ=os.environ,
            lifetime=lifetime,
            options=frozen,
            documents=documents,
            database=database,
        )

    def port(
        self,
        name: AnyPort,
        settings: Settings,
        *,
        lifetime: ClientLifetime | None = None,
        documents: Any = None,
        database: str | None = None,
        **options: Any,
    ) -> Any:
        """Build the port ``name``; ``options`` are strict (an unknown key raises ``TypeError``)."""
        ctx = self.context(
            settings, lifetime=lifetime, documents=documents, database=database, options=options
        )
        return self.create(name, ctx)

    async def aport(
        self,
        name: AnyPort,
        settings: Settings,
        *,
        lifetime: ClientLifetime | None = None,
        documents: Any = None,
        database: str | None = None,
        **options: Any,
    ) -> Any:
        """:meth:`port` for an async factory (the factory returns an awaitable)."""
        built = self.port(
            name, settings, lifetime=lifetime, documents=documents, database=database, **options
        )
        return await built


def provider_module() -> ModuleType:
    """The Azure provider module, imported on first use by its explicit name."""
    return importlib.import_module(PROVIDER_MODULE)


def select_worker_backends(settings: Settings) -> WorkerBackends:
    """The ``WorkerBackends`` for ``settings.platform``; see the module docstring."""
    registry = WorkerBackendRegistry()
    target = settings.platform
    if target is DeploymentTarget.AZURE:
        provider = provider_module()
        provider.register(registry)
        return WorkerBackends(registry.for_target(target), provider.AzureWorkerRuntime())
    registry.load_entry_points()
    return WorkerBackends(registry.for_target(target), None)
