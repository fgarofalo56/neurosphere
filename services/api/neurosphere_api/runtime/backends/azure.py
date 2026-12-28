"""The API's Azure provider (PRP-87 item 3): shared Cosmos state and the API-local ports.

:class:`AzureRuntime` owns the ONE shared Cosmos client of a composition: it honours
``CompositionOverrides.cosmos_client_factory`` exactly as ``compose_app`` did before the seam
(an overridden client is never provisioned or verified), caches the client and its failure
reason, and runs the ``cosmos_containers`` startup step (create on the local emulator, verify
elsewhere). ``register`` fills the API-local ports; each factory wraps today's constructor
exactly (same class, same arguments, same container). Azure classes import on first use, so
the module loads no store module and a patched factory is looked up at call time.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable, Collection, Mapping
from typing import Any, Final

from neurosphere_core.cloud import Settings
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.platform.azure.context import AzureBackendContext
from neurosphere_core.platform.azure.stores import check_options
from neurosphere_core.platform.registry import BackendContext, BackendFactory
from neurosphere_core.platform.target import DeploymentTarget
from neurosphere_core.stores import CONTAINERS, ensure_local_containers

from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.backends.table import ApiBackendRegistry
from neurosphere_api.runtime.builders import ComponentUnavailableError
from neurosphere_api.runtime.overrides import CompositionOverrides

__all__ = ["AzureRuntime", "ContainerMissingError", "register"]

#: Local emulator endpoint when ``NS_COSMOS_ENDPOINT`` is unset (the price store's sync client).
_LOCAL_COSMOS_DEFAULT: Final = "https://127.0.0.1:8081"
_SEARCH_GOV_AUDIENCE: Final = "https://search.azure.us"
#: ``DefaultAzureCredential`` keywords the API builders pass, and ``managed_identity_only``.
_CREDENTIAL_OPTIONS: Final = (
    "authority",
    "exclude_environment_credential",
    "managed_identity_client_id",
    "managed_identity_only",
)


class ContainerMissingError(Exception):
    """Outside local a declared container is absent (infrastructure creates it, never the API)."""


class AzureRuntime:
    """Shared Cosmos state of one composition (client, cached failure, override flag)."""

    def __init__(self, overrides: CompositionOverrides | None = None) -> None:
        self._overrides = overrides or CompositionOverrides()
        self.cosmos: Any | None = None
        self.cosmos_error: str | None = None
        self.overridden = False

    def cosmos_client(self, from_settings: Callable[[], Any] | None) -> Any:
        """The shared client, built once; the failure reason is cached too."""
        if self.cosmos is not None:
            return self.cosmos
        if self.cosmos_error is not None:
            raise ComponentUnavailableError(self.cosmos_error)
        try:
            if self._overrides.cosmos_client_factory is not None:
                self.overridden = True
                self.cosmos = self._overrides.cosmos_client_factory()
            elif from_settings is not None:
                self.cosmos = from_settings()
            else:
                raise ComponentUnavailableError("cosmos_unconfigured")
        except ComponentUnavailableError as exc:
            self.cosmos_error = exc.reason
            raise
        except InvalidSchemaError:
            self.cosmos_error = "cosmos_unconfigured"
            raise ComponentUnavailableError("cosmos_unconfigured") from None
        return self.cosmos

    @property
    def provisions(self) -> bool:
        """True when a settings-built client exists, so the container step has work to do."""
        return self.cosmos is not None and not self.overridden

    async def prepare_containers(self, settings: Settings, database: str) -> None:
        """``NS_ENV=local``: create the registry containers; elsewhere only verify they exist."""
        client = self.cosmos
        if client is None:
            return
        if settings.env == "local":
            await ensure_local_containers(client, settings, database=database)
        else:
            await _verify_containers(client, database)


async def _verify_containers(client: Any, database: str) -> None:
    from azure.cosmos.exceptions import CosmosResourceNotFoundError

    db = client.get_database_client(database)
    for spec in CONTAINERS:
        try:
            await db.get_container_client(spec.name).read()
        except CosmosResourceNotFoundError:
            raise ContainerMissingError from None


# -- factories -------------------------------------------------------------------------------


def _azure(ctx: BackendContext) -> AzureBackendContext:
    if not isinstance(ctx, AzureBackendContext):
        raise TypeError("the Azure provider needs an AzureBackendContext")
    return ctx


def _load(module: str, name: str) -> Any:
    return getattr(importlib.import_module(module), name)


def _options(ctx: BackendContext, allowed: Collection[str], what: str) -> Mapping[str, Any]:
    """The call's options, refused when a key is outside ``allowed`` (never silently ignored)."""
    options = _azure(ctx).options
    check_options(options, allowed, what)
    return options


def _from_client(
    module: str,
    name: str,
    defaults: Mapping[str, Any] | None = None,
    *,
    allowed: Collection[str] = ("container",),
) -> BackendFactory:
    def factory(ctx: BackendContext) -> object:
        azure = _azure(ctx)
        check_options(azure.options, allowed, name)
        cls = _load(module, name)
        client = azure.cosmos_client()
        database = azure.database_name()
        return cls.from_client(client, database=database, **{**(defaults or {}), **azure.options})

    return factory


def _cosmos_client(ctx: BackendContext) -> object:
    _options(ctx, (), "cosmos_client")
    return _azure(ctx).cosmos_client()


def _cosmos_database(ctx: BackendContext) -> object:
    _options(ctx, (), "cosmos_database")
    return _azure(ctx).database()


def _sync_cosmos_client(ctx: BackendContext) -> object:
    """A sync Cosmos client (the price store runs it on a thread); ``options["account"]``."""
    azure = _azure(ctx)
    check_options(azure.options, ("account",), "sync_cosmos_client")
    cosmos = importlib.import_module("azure.cosmos")
    factories = importlib.import_module("neurosphere_core.clients.factories")
    if ctx.settings.env == "local":
        key = os.environ.get(factories.ENV_COSMOS_KEY)
        if not key:
            raise ComponentUnavailableError("cosmos_key_missing")
        endpoint = os.environ.get(factories.ENV_COSMOS_ENDPOINT, _LOCAL_COSMOS_DEFAULT)
        return cosmos.CosmosClient(endpoint, key, enable_endpoint_discovery=False)
    account = azure.options.get("account")
    if not account:
        raise ComponentUnavailableError("cosmos_account_missing")
    profile = ctx.settings.cloud_profile
    identity = importlib.import_module("azure.identity")
    return cosmos.CosmosClient(
        profile.cosmos_endpoint(account),
        identity.DefaultAzureCredential(authority=profile.login_host),
    )


def _credential(ctx: BackendContext) -> object:
    """``DefaultAzureCredential(**options)`` (aio); the caller registers it for close.

    ``managed_identity_only`` gives a ``ManagedIdentityCredential``: the system-assigned identity
    without ``managed_identity_client_id``, never the default chain's ambient credentials.
    """
    options = _options(ctx, _CREDENTIAL_OPTIONS, "credential")
    if options.get("managed_identity_only"):
        return _load("azure.identity.aio", "ManagedIdentityCredential")(
            client_id=options.get("managed_identity_client_id"), authority=options["authority"]
        )
    return _load("azure.identity.aio", "DefaultAzureCredential")(**options)


def _blob_container_client(ctx: BackendContext) -> object:
    """``options``: ``container`` plus ``connection_string`` (local) or ``account_url`` and
    ``credential``. A malformed connection string raises ``ValueError`` for the caller."""
    options = _options(
        ctx,
        ("container", "connection_string", "account_url", "credential"),
        "blob_container_client",
    )
    container_client = _load("azure.storage.blob.aio", "ContainerClient")
    if "connection_string" in options:
        return container_client.from_connection_string(
            options["connection_string"], options["container"]
        )
    return container_client(
        options["account_url"], options["container"], credential=options["credential"]
    )


def _search_client(ctx: BackendContext) -> object:
    """``options``: ``service``, ``index_name``, ``credential``."""
    options = _options(ctx, ("service", "index_name", "credential"), "search_client")
    create = _load("neurosphere_core.search.azure.client", "create_search_client")
    return create(
        ctx.settings.cloud_profile,
        service=options["service"],
        index_name=options["index_name"],
        credential=options["credential"],
    )


def _search_index_client(ctx: BackendContext) -> object:
    """``options``: ``service``, ``credential``. Government uses the Azure Government audience."""
    options = _options(ctx, ("service", "credential"), "search_index_client")
    profile = ctx.settings.cloud_profile
    audience = _SEARCH_GOV_AUDIENCE if profile.cloud.value == "government" else None
    kwargs: dict[str, Any] = {"audience": audience} if audience else {}
    index_client = _load("azure.search.documents.indexes.aio", "SearchIndexClient")
    return index_client(
        profile.search_endpoint(options["service"]), options["credential"], **kwargs
    )


def _eventhub_producer(ctx: BackendContext) -> object:
    """``options``: ``eventhub_name``, ``namespace``, ``credential`` (the lifetime is the ctx's)."""
    options = _options(ctx, ("eventhub_name", "namespace", "credential"), "eventhub_producer")
    create = _load("neurosphere_core.clients", "create_eventhub_producer")
    return create(
        ctx.settings,
        lifetime=ctx.lifetime,
        eventhub_name=options["eventhub_name"],
        namespace=options["namespace"],
        credential=options["credential"],
    )


def _audit_search_store(ctx: BackendContext) -> object:
    return _from_client(
        "neurosphere_api.audit.search_store", "CosmosAuditSearchStore", {"container": "audit"}
    )(ctx)


def _apply_record_lookup(ctx: BackendContext) -> object:
    """``CosmosApplyRecordLookup(client, database=, container=)``; ``options["container"]``."""
    azure = _azure(ctx)
    check_options(azure.options, ("container",), "apply_record_lookup")
    cls = _load("neurosphere_workers.publication", "CosmosApplyRecordLookup")
    client = azure.cosmos_client()
    database = azure.database_name()
    return cls(client, database=database, **azure.options)


def _apim_record_store(ctx: BackendContext) -> object:
    """``apim_record_store(client, database=, registration=[, container=])``."""
    azure = _azure(ctx)
    check_options(azure.options, ("registration", "container"), "apim_record_store")
    build = _load("neurosphere_workers.actions.apim", "apim_record_store")
    client = azure.cosmos_client()
    database = azure.database_name()
    return build(client, database=database, **azure.options)


def _sandbox_store(ctx: BackendContext) -> object:
    """``CosmosSandboxStore(client)`` (the builder wraps it in ``SandboxRepository``)."""
    _options(ctx, (), "sandbox_store")
    return _load("neurosphere_api.sandbox.repository_cosmos", "CosmosSandboxStore")(
        _azure(ctx).cosmos_client()
    )


def _binding_store(ctx: BackendContext) -> object:
    """``CosmosBindingStore(options["admin"])`` over an admin-config repository."""
    options = _options(ctx, ("admin",), "binding_store")
    return _load("neurosphere_core.governance.policy", "CosmosBindingStore")(options["admin"])


def _capture_policy_store(ctx: BackendContext) -> object:
    default = _load("neurosphere_core.interactions", "DEFAULT_CAPTURE_POLICY_CONTAINER")
    return _from_client(
        "neurosphere_core.interactions", "CosmosCapturePolicyStore", {"container": default}
    )(ctx)


_GOVERNANCE = "neurosphere_core.governance.policy"
_JOB_OPTIONS = ("container", "customer_id")

AZURE_API_FACTORIES: Final[Mapping[ApiPortName, BackendFactory]] = {
    ApiPortName.cosmos_client: _cosmos_client,
    ApiPortName.cosmos_database: _cosmos_database,
    ApiPortName.sync_cosmos_client: _sync_cosmos_client,
    ApiPortName.credential: _credential,
    ApiPortName.blob_container_client: _blob_container_client,
    ApiPortName.search_client: _search_client,
    ApiPortName.search_index_client: _search_index_client,
    ApiPortName.eventhub_producer: _eventhub_producer,
    ApiPortName.conversation_store: _from_client(
        "neurosphere_api.copilot", "CosmosConversationStore"
    ),
    ApiPortName.report_store: _from_client("neurosphere_api.reports", "CosmosReportStore"),
    ApiPortName.sandbox_store: _sandbox_store,
    ApiPortName.audit_search_store: _audit_search_store,
    ApiPortName.apply_record_lookup: _apply_record_lookup,
    ApiPortName.apim_record_store: _apim_record_store,
    ApiPortName.binding_store: _binding_store,
    ApiPortName.policy_definition_store: _from_client(_GOVERNANCE, "CosmosPolicyDefinitionStore"),
    ApiPortName.violation_store: _from_client(_GOVERNANCE, "CosmosViolationStore"),
    ApiPortName.exception_store: _from_client(_GOVERNANCE, "CosmosExceptionStore"),
    ApiPortName.evaluation_status_store: _from_client(_GOVERNANCE, "CosmosEvaluationStatusStore"),
    ApiPortName.interaction_index: _from_client(
        "neurosphere_core.interactions", "CosmosInteractionIndex"
    ),
    ApiPortName.capture_policy_store: _capture_policy_store,
    ApiPortName.job_store: _from_client(
        "neurosphere_core.lifecycle.jobs_cosmos", "CosmosJobStore", allowed=_JOB_OPTIONS
    ),
    ApiPortName.hold_registry: _from_client(
        "neurosphere_core.lifecycle.cosmos", "CosmosHoldRegistry", allowed=_JOB_OPTIONS
    ),
    ApiPortName.request_queue: _from_client(
        "neurosphere_core.lifecycle.cosmos", "CosmosRequestQueue", allowed=_JOB_OPTIONS
    ),
    ApiPortName.outbox_store: _from_client(
        "neurosphere_core.notifications.cosmos_store",
        "CosmosOutboxStore",
        allowed=("container", "row_ttl_seconds"),
    ),
    ApiPortName.source_status_store: _from_client(
        "neurosphere_core.sources_status", "CosmosSourceStatusRepository"
    ),
    ApiPortName.revision_store: _from_client(
        "neurosphere_core.catalog.revisions", "CosmosRevisionStore"
    ),
    ApiPortName.estate_status_store: _from_client(
        "neurosphere_core.admin.estate.cosmos", "CosmosConnectorStatusRepository"
    ),
    ApiPortName.feedback_store: _from_client(
        "neurosphere_core.recommendations.matching",
        "CosmosFeedbackStore",
        allowed=("container", "ttl_days"),
    ),
}


def register(registry: ApiBackendRegistry) -> None:
    """Register the API-local Azure ports (the core ports are ``platform.azure.register``)."""
    for port, factory in AZURE_API_FACTORIES.items():
        registry.register(DeploymentTarget.AZURE, port, factory)
