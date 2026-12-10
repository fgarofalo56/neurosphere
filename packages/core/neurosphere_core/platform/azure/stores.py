"""Azure factories for the core ports: each wraps today's constructor exactly (PRP-87 item 3).

Three constructor shapes occur in the API builders and each has one helper:

* ``Cls.from_client(client, database=..., **options)`` (most stores);
* ``Cls(client, database=..., **options)`` (``CosmosPolicyRepository``);
* ``Cls(database.get_container_client(container))`` (catalog, review queue, aggregates, ledger).

``options`` carries exactly the extra arguments the builder passes today. A container that a
builder names with a literal is the factory's default, so a builder that passes nothing gets the
same container. The Azure classes import lazily: registering the factories loads no store module.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Collection, Mapping
from typing import TYPE_CHECKING, Any, Final

from neurosphere_core.platform.registry import BackendContext, BackendFactory, PortName

if TYPE_CHECKING:
    from neurosphere_core.platform.azure.registration import AzureBackendContext

__all__ = ["AZURE_FACTORIES", "DEFAULT_CONTAINERS", "check_options"]

#: Container names the API builders spell as literals or module constants today.
DEFAULT_CONTAINERS: Final[Mapping[str, str]] = {
    "catalog": "catalog",
    "aggregates": "aggregates",
    "audit": "audit",
    "audit_tail": "audit_tail",
}


def azure_context(ctx: BackendContext) -> AzureBackendContext:
    """The Azure view of ``ctx``; a plain ``BackendContext`` here is a wiring bug."""
    from neurosphere_core.platform.azure.registration import AzureBackendContext

    if not isinstance(ctx, AzureBackendContext):
        raise TypeError("the Azure provider needs an AzureBackendContext")
    return ctx


def _load(module: str, name: str) -> Any:
    return getattr(importlib.import_module(module), name)


def check_options(options: Mapping[str, Any], allowed: Collection[str], what: str) -> None:
    """Refuse an option key outside ``allowed``: a misspelt key must never select a default.

    A ``from_client`` store would reject an unknown keyword anyway, but a dict-reading factory
    (``options.get("container")``) would silently ignore it and bind the default container.
    """
    for key in sorted(options):
        if key not in allowed:
            raise TypeError(f"unknown option {key!r} for {what}; allowed: {sorted(allowed)}")


def from_client(
    module: str,
    name: str,
    defaults: Mapping[str, Any] | None = None,
    *,
    allowed: Collection[str] = ("container",),
) -> BackendFactory:
    def factory(ctx: BackendContext) -> object:
        azure = azure_context(ctx)
        check_options(azure.options, allowed, name)
        cls = _load(module, name)
        client = azure.cosmos_client()
        database = azure.database_name()
        return cls.from_client(client, database=database, **{**(defaults or {}), **azure.options})

    return factory


def direct_client(
    module: str, name: str, *, allowed: Collection[str] = ("container",)
) -> BackendFactory:
    def factory(ctx: BackendContext) -> object:
        azure = azure_context(ctx)
        check_options(azure.options, allowed, name)
        cls = _load(module, name)
        client = azure.cosmos_client()
        database = azure.database_name()
        return cls(client, database=database, **azure.options)

    return factory


def container_store(
    module: str, name: str, default_container: Callable[[], str] | str | None
) -> BackendFactory:
    def factory(ctx: BackendContext) -> object:
        azure = azure_context(ctx)
        check_options(azure.options, ("container",), name)
        cls = _load(module, name)
        container = azure.options.get("container")
        if container is None:
            container = default_container() if callable(default_container) else default_container
        return cls(azure.database().get_container_client(container))

    return factory


def _review_queue_container() -> str:
    return str(
        _load("neurosphere_core.catalog.review_queue_cosmos", "DEFAULT_REVIEW_QUEUE_CONTAINER")
    )


def price_snapshot_store(ctx: BackendContext) -> object:
    """``options["client"]`` is the SYNC Cosmos client the price store runs on (a thread)."""
    azure = azure_context(ctx)
    check_options(azure.options, ("client",), "price_snapshot_store")
    cls = _load("neurosphere_core.pricing.cosmos_store", "CosmosPriceSnapshotStore")
    return cls.from_client(azure.options["client"], database=azure.database_name())


def siem_sink(ctx: BackendContext) -> object:
    """``options["producer"]`` is the Event Hubs producer (fake in tests, built by the caller)."""
    azure = azure_context(ctx)
    check_options(azure.options, ("producer",), "siem_sink")
    return _load("neurosphere_core.audit.siem_eventhubs", "EventHubsSiemSink")(
        azure.options["producer"]
    )


def search(ctx: BackendContext) -> object:
    """``AzureAuthorizedSearch(backend, cloud=cloud)``; ``options``: ``backend``, ``cloud``."""
    azure = azure_context(ctx)
    check_options(azure.options, ("backend", "cloud"), "search")
    cls = _load("neurosphere_core.search.azure", "AzureAuthorizedSearch")
    return cls(azure.options["backend"], cloud=azure.options["cloud"])


def index_sink(ctx: BackendContext) -> object:
    azure = azure_context(ctx)
    check_options(azure.options, ("backend",), "index_sink")
    return _load("neurosphere_core.search.indexer", "AzureIndexSink")(azure.options["backend"])


def token_provider(ctx: BackendContext) -> object:
    """``AzureTokenProvider`` over ``options["credential"]`` (the caller creates and owns it)."""
    from neurosphere_core.platform.azure.tokens import AzureTokenProvider

    azure = azure_context(ctx)
    check_options(azure.options, ("credential",), "token_provider")
    return AzureTokenProvider(azure.options["credential"])


_ADMIN = ("neurosphere_core.admin", "CosmosAdminConfigRepository")

AZURE_FACTORIES: Final[Mapping[PortName, BackendFactory]] = {
    PortName.catalog_repository: container_store(
        "neurosphere_core.catalog.repo.cosmos", "CosmosCatalogRepository", "catalog"
    ),
    PortName.review_queue: container_store(
        "neurosphere_core.catalog.review_queue_cosmos",
        "CosmosReviewQueue",
        _review_queue_container,
    ),
    PortName.aggregate_store: container_store(
        "neurosphere_core.aggregates.cosmos", "CosmosAggregateStore", "aggregates"
    ),
    # No default container: the ledger container comes from ``LedgerSettings`` (``container``).
    PortName.ledger_store: container_store(
        "neurosphere_core.ledger.cosmos", "CosmosLedgerStore", None
    ),
    PortName.evaluation_store: from_client(
        "neurosphere_core.evaluation.cosmos_store",
        "CosmosEvaluationStore",
        allowed=("results_container", "runs_container"),
    ),
    PortName.recommendation_store: from_client(
        "neurosphere_core.recommendations.cosmos_store", "CosmosRecommendationStore"
    ),
    PortName.policy_store: direct_client("neurosphere_core.auth.scope", "CosmosPolicyRepository"),
    PortName.policy_admin_store: from_client(
        "neurosphere_core.auth.scope.policy_admin", "CosmosPolicyAdminRepository"
    ),
    PortName.revocation_store: from_client(
        "neurosphere_core.auth.revocation",
        "CosmosRevocationStore",
        allowed=("container", "retention_seconds"),
    ),
    PortName.audit_store: from_client(
        "neurosphere_core.audit.cosmos_store",
        "CosmosAuditStore",
        {
            "container": DEFAULT_CONTAINERS["audit"],
            "tail_container": DEFAULT_CONTAINERS["audit_tail"],
        },
        allowed=("container", "tail_container"),
    ),
    PortName.intent_store: from_client(
        "neurosphere_core.actions.cosmos_store", "CosmosIntentStore"
    ),
    PortName.execution_control: from_client(
        "neurosphere_core.actions.cosmos_store", "CosmosExecutionControl"
    ),
    PortName.hitl_store: from_client("neurosphere_core.hitl_cosmos.store", "CosmosHitlStore"),
    PortName.decision_store: from_client(
        "neurosphere_core.hitl_cosmos.store", "CosmosDecisionStore"
    ),
    PortName.price_snapshot_store: price_snapshot_store,
    PortName.admin_config_store: from_client(*_ADMIN, allowed=("container", "cloud", "clock")),
    PortName.mcp_server_store: from_client(
        "neurosphere_core.mcp.cosmos_store", "CosmosMcpServerStore"
    ),
    PortName.gateway_store: from_client("neurosphere_core.gateway", "CosmosGatewayStore"),
    PortName.siem_sink: siem_sink,
    PortName.search: search,
    PortName.index_sink: index_sink,
    PortName.token_provider: token_provider,
}
