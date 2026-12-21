"""Catalog search composition (PRP-35 item 3): ``NS_SEARCH_*``.

Called by the data builder (``data._catalog``); it is a helper, not a ``BuilderSpec``, so it adds
no component and no entry to the fixed builder order.

======================  ===========================================================================
``NS_SEARCH_PROVIDER``  unset: no search is composed; ``catalog_graph.search`` fails closed with
                        503 ``search_unavailable`` (behaviour unchanged).
                        ``fixture``: in-process BM25 index fed from the catalog.
                        ``azure``: Azure AI Search behind ``FallbackAuthorizedSearch``; the
                        in-process fixture answers (and Azure is never called) while the capability
                        matrix row ``ai_search.base`` is not supported for the deployment cloud and
                        ``NS_SEARCH_REGION``, or no service is configured.
``NS_SEARCH_SERVICE``   Azure AI Search service name (host comes from the cloud profile only).
``NS_SEARCH_INDEX``     index name (default ``neurosphere-catalog``; created by IaC/operator).
``NS_SEARCH_REGION``    deployment region used for the capability lookup.
``NS_SEARCH_REFRESH_SECONDS``  per-scope re-index interval (default 30).
``NS_SEARCH_ENSURE_INDEX``  default false. When true and Azure serves, the catalog index
                        (``catalog_index_definition()``) is created or updated once at startup;
                        needs index-write RBAC (Search Service Contributor). False creates
                        nothing; an operator script may use the same definition.
``NS_SEARCH_MODE``      ``lexical`` (default): nothing below runs. ``hybrid`` (PRP-135): lexical and
                        vector legs fused by RRF, composed only when the ``embedding`` runtime
                        (``NS_EMBEDDING_*``, see ``builders/embedding.py``) is healthy; otherwise
                        search stays lexical and ``SearchRuntime.hybrid_reason`` says why. The
                        Azure vector leg needs a supported ``ai_search.vector_search`` matrix row
                        (none is verified); Government with Azure search stays lexical.
``NS_SEARCH_VECTOR_INDEX``  optional separate Azure index name used instead of ``NS_SEARCH_INDEX``
                        when the vector leg is on Azure, so the lexical index is left untouched.
======================  ===========================================================================

Stored setting (PRP-45): a ``search`` setting in the startup snapshot beats ``NS_SEARCH_*``
(provider ``azure`` on the stored service and index; ``enabled false`` composes no search);
the region and refresh interval stay env. Restart to apply.

Document keys: Azure keys are URL-safe base64 of the canonical id (``entity_id`` holds the
canonical id and is what grants filter on); see ``neurosphere_core.search.azure.schema``.

Government guard: with ``azure`` in a Government cloud, a disabled capability row or a missing
region/service never falls back to the in-process fixture; the catalog component fails with
reason ``search_<cause>`` (visible on ``/readyz``). Commercial keeps the fixture fallback.

Concurrency: refreshes are single-flight **per scope** (a bounded table of per-scope locks);
one scope's slow refresh never delays another scope's search.

Freshness: the indexer enumerates the catalog only **with the calling principal's own scope**
(there is no unscoped listing), so the index is refreshed lazily at search time, per scope, at most
every ``NS_SEARCH_REFRESH_SECONDS``, and immediately after ``SearchRuntime.invalidate()`` (call it
after a catalog write). Every hit is then re-fetched through the repository with the caller's
scope (``RepositoryGraphQuery.search``), and the search implementations filter by scope before
ranking; this module adds no unfiltered query path. Authentication to Azure is
``DefaultAzureCredential`` (managed identity) only; there is no key or connection string.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final, Literal, cast

from neurosphere_core.admin.runtime import search_init_args
from neurosphere_core.capabilities import CapabilityResult
from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.catalog.graph import RepositoryGraphQuery
from neurosphere_core.catalog.protocol import GraphQuery, GraphResult, GraphSearchRequest
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.platform.registry import PortName
from neurosphere_core.scope import IdentityScope
from neurosphere_core.search.azure import FallbackAuthorizedSearch, azure_search_capability
from neurosphere_core.search.azure.schema import catalog_index_definition, ensure_index
from neurosphere_core.search.azure.vector import (
    AzureVectorIndexSink,
    AzureVectorRetriever,
    azure_vector_capability,
)
from neurosphere_core.search.hybrid import HybridAuthorizedSearch
from neurosphere_core.search.indexer import (
    CatalogIndexer,
    CompositeIndexSink,
    FixtureSearchStore,
    IndexSink,
)
from neurosphere_core.search.vector import InProcessCosineIndex, VectorIndexSink
from neurosphere_core.search.write_hook import IndexingCatalogRepository
from pydantic import ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_api.admin.system.stored import STORED_SETTINGS
from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import BuildContext, ComponentUnavailableError
from neurosphere_api.runtime.builders.embedding import EMBEDDING_RUNTIME

__all__ = [
    "IndexedGraphQuery",
    "SearchRuntime",
    "SearchSettings",
    "build_catalog_graph",
    "wrap_catalog_for_search",
]

_log = logging.getLogger("neurosphere_api.runtime.search")
_SCOPE_CACHE_LIMIT: Final = 1024


class SearchSettings(BaseSettings):
    """``NS_SEARCH_*``. Unset provider means no search is composed."""

    model_config = SettingsConfigDict(env_prefix="NS_SEARCH_", frozen=True, extra="forbid")

    provider: Literal["fixture", "azure"] | None = None
    service: str | None = None
    index: str = "neurosphere-catalog"
    region: str | None = None
    refresh_seconds: float = 30.0
    ensure_index: bool = False
    mode: Literal["lexical", "hybrid"] = "lexical"
    vector_index: str | None = None

    @field_validator("provider", "service", "region", "vector_index", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value


@dataclass(frozen=True, slots=True)
class SearchRuntime:
    """What is composed; published on ``app.state.search_runtime`` for status and write hooks."""

    provider: Literal["fixture", "azure"]
    azure_enabled: bool
    #: Why Azure is not serving (None when it is, or when the provider is ``fixture``).
    disabled_reason: str | None
    indexer: CatalogIndexer
    _invalidate: Callable[[], None]
    #: True when hybrid (lexical + vector) ranking is composed (PRP-135).
    hybrid: bool = False
    #: Why hybrid is not composed although ``NS_SEARCH_MODE=hybrid`` (``None`` when it is, or off).
    hybrid_reason: str | None = None

    def invalidate(self) -> None:
        """Re-index on the next search of every scope (call after a catalog write)."""
        self._invalidate()


class IndexedGraphQuery(RepositoryGraphQuery):
    """``RepositoryGraphQuery`` that refreshes the index (scoped to the caller) before searching."""

    def __init__(
        self,
        repository: CatalogRepository,
        search: Any,
        indexer: CatalogIndexer,
        *,
        refresh_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(repository, search)
        self._indexer = indexer
        self._refresh_seconds = refresh_seconds
        self._clock = clock
        self._fresh_until: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def invalidate(self) -> None:
        self._fresh_until.clear()

    def _lock_for(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            if len(self._locks) >= _SCOPE_CACHE_LIMIT:  # bounded: drop locks nobody holds
                self._locks = {k: v for k, v in self._locks.items() if v.locked()}
            lock = self._locks[key] = asyncio.Lock()
        return lock

    async def _sync(self, scope: IdentityScope) -> None:
        # scope_hash is a content hash in production; the domains make the key explicit.
        key = f"{scope.scope_hash}|{'|'.join(sorted(scope.allowed_domains))}"
        if self._fresh_until.get(key, -1.0) > self._clock():
            return
        async with self._lock_for(key):  # single-flight per scope, never a global lock
            if self._fresh_until.get(key, -1.0) > self._clock():
                return
            try:
                await self._indexer.refresh(scope)
            except Exception as exc:  # stale results beat a failed search; never log bodies
                _log.warning("catalog index refresh failed: %s", type(exc).__name__)
                return
            if len(self._fresh_until) >= _SCOPE_CACHE_LIMIT:
                self._fresh_until.clear()
            self._fresh_until[key] = self._clock() + self._refresh_seconds

    async def search(self, scope: IdentityScope, request: GraphSearchRequest) -> GraphResult:
        await self._sync(scope)
        return await super().search(scope, request)


def _azure_capability(ctx: BuildContext, settings: SearchSettings) -> CapabilityResult | str:
    """The matrix row result, or a reason string when it cannot even be looked up."""
    if not settings.region:
        return "search_region_missing"
    try:
        return azure_search_capability(ctx.settings.cloud_profile.cloud.value, settings.region)
    except (ValidationError, ValueError):
        return "search_region_invalid"


def _credential(ctx: BuildContext) -> Any:
    credential = ctx.port(
        ApiPortName.credential,
        authority=ctx.settings.cloud_profile.login_host,
        exclude_environment_credential=ctx.settings.env != "local",
    )
    ctx.lifetime.register(credential)  # type: ignore[arg-type]  # closes via close()
    return credential


def _azure_backend(
    ctx: BuildContext, settings: SearchSettings, credential: Any | None = None
) -> Any | None:
    override = ctx.overrides.backend("search_client")
    if override is not None:
        return override
    if not settings.service:
        return None
    credential = credential or _credential(ctx)
    try:
        client = ctx.port(
            ApiPortName.search_client,
            service=settings.service,
            index_name=settings.index,
            credential=credential,
        )
    except (ValueError, InvalidSchemaError):
        raise ComponentUnavailableError("search_service_invalid") from None
    ctx.on_shutdown(client.close)
    return client


def _index_admin_client(
    ctx: BuildContext, settings: SearchSettings, credential: Any | None
) -> Any | None:
    """The index-management client (override ``search_index_client`` in tests), or ``None``."""
    override = ctx.overrides.backend("search_index_client")
    if override is not None:
        return override
    if not settings.service:
        return None
    try:
        client = ctx.port(
            ApiPortName.search_index_client,
            service=settings.service,
            credential=credential or _credential(ctx),
        )
    except (ValueError, InvalidSchemaError):
        raise ComponentUnavailableError("search_service_invalid") from None
    ctx.on_shutdown(client.close)
    return client


def _search_settings(ctx: BuildContext) -> SearchSettings:
    """``NS_SEARCH_*`` overlaid with the stored ``search`` setting (PRP-45, init arguments)."""
    snapshot = ctx.maybe_shared(STORED_SETTINGS)
    stored = None if snapshot is None else snapshot.setting("search")
    if stored is None:
        return SearchSettings()
    cloud = ctx.settings.cloud_profile.cloud.value
    try:
        args = search_init_args(stored, cloud=cloud)  # type: ignore[arg-type]
    except InvalidSchemaError:
        raise ComponentUnavailableError("search_settings_invalid") from None
    return SearchSettings(**args)


def _register_ensure_index(
    ctx: BuildContext,
    settings: SearchSettings,
    credential: Any | None,
    vector_dimensions: int | None = None,
) -> None:
    """Create or update the catalog index once at startup (opt-in, needs index-write RBAC)."""
    admin = _index_admin_client(ctx, settings, credential)
    if admin is None:
        return
    definition = catalog_index_definition(settings.index, vector_dimensions=vector_dimensions)

    async def _ensure() -> None:
        await ensure_index(admin, definition)

    ctx.on_startup(_ensure)


def wrap_catalog_for_search(
    ctx: BuildContext, repository: CatalogRepository
) -> tuple[CatalogRepository, GraphQuery | None]:
    """Compose search for ``repository``: ``(repository to publish, graph or None)``.

    The single call the data builder makes. With a provider configured the repository is wrapped
    in :class:`IndexingCatalogRepository`: a create, update or deprecate is upserted into the
    sink at once (a sink failure never fails the write) and ``SearchRuntime.invalidate()`` is
    called. With no provider the repository is returned unchanged.
    """
    graph = build_catalog_graph(ctx, repository)
    runtime = getattr(ctx.app.state, "search_runtime", None)
    if graph is None or not isinstance(runtime, SearchRuntime):
        return repository, graph
    wrapped = IndexingCatalogRepository(repository, runtime.indexer, on_write=runtime.invalidate)
    return cast(CatalogRepository, wrapped), graph


def _azure_vector_supported(ctx: BuildContext, settings: SearchSettings) -> bool:
    """True only when the matrix row for Azure AI Search vector search is supported here."""
    if not settings.region:
        return False
    try:
        result = azure_vector_capability(ctx.settings.cloud_profile.cloud.value, settings.region)
    except (ValidationError, ValueError):
        return False
    return result.status == "supported"


def _azure_vector_dims(ctx: BuildContext, settings: SearchSettings) -> int | None:
    """Vector dimensions for the Azure index, or ``None`` (the usual case: no vector field)."""
    if settings.mode != "hybrid" or settings.provider != "azure":
        return None
    runtime = ctx.maybe_shared(EMBEDDING_RUNTIME)
    if runtime is None or runtime.service is None:
        return None
    if ctx.settings.cloud_profile.cloud.value == "government":
        return None
    return runtime.service.space.dimensions if _azure_vector_supported(ctx, settings) else None


def _compose_hybrid(
    ctx: BuildContext,
    settings: SearchSettings,
    lexical: Any,
    sink: IndexSink,
    azure_enabled: bool,
) -> tuple[Any, IndexSink] | str:
    """Wrap ``lexical`` in hybrid search, or return the closed reason it cannot be (PRP-135).

    Needs a healthy embedding provider. Azure AI Search serves the vector leg only when its matrix
    row is supported (none is verified today, so the in-process cosine index serves it); in
    Government with Azure search the vector leg stays disabled and search stays lexical.
    """
    runtime = ctx.maybe_shared(EMBEDDING_RUNTIME)
    if runtime is None or runtime.service is None:
        return runtime.reason if runtime and runtime.reason else "embedding_disabled"
    service = runtime.service
    cloud = ctx.settings.cloud_profile.cloud.value
    if settings.provider == "azure" and cloud == "government":
        return "embedding_capability_unavailable"
    vector_backend: Any
    vector_sink: IndexSink
    if azure_enabled and _azure_vector_supported(ctx, settings):
        backend = _azure_backend(ctx, settings)
        if backend is None:
            return "search_service_missing"
        vector_backend = AzureVectorRetriever(backend, space=service.space)
        vector_sink = AzureVectorIndexSink(service, backend, space=service.space)
    else:
        index = InProcessCosineIndex(service.space)
        vector_backend = index
        vector_sink = VectorIndexSink(service, index)
    hybrid = HybridAuthorizedSearch(lexical, vector_backend, service)
    return hybrid, CompositeIndexSink(sink, vector_sink)


def build_catalog_graph(ctx: BuildContext, repository: CatalogRepository) -> GraphQuery | None:
    """The catalog graph with search composed from ``NS_SEARCH_*``; ``None`` when unset."""
    try:
        settings = _search_settings(ctx)
    except ValidationError:
        raise ComponentUnavailableError("search_settings_invalid") from None
    provider_name = settings.provider
    if provider_name is None:
        return None

    store = FixtureSearchStore()
    sink: IndexSink = store
    search: Any = store
    azure_enabled = False
    reason: str | None = None

    vector_dims = _azure_vector_dims(ctx, settings)
    if vector_dims is not None and settings.vector_index:
        settings = settings.model_copy(update={"index": settings.vector_index})
    if settings.provider == "azure":
        capability = _azure_capability(ctx, settings)
        backend = None
        credential: Any | None = None
        if isinstance(capability, str):
            reason = capability
        elif capability.status != "supported":
            reason = capability.reason_code or "capability_unavailable"
        else:
            # Only a supported row may construct a client; nothing is requested otherwise.
            credential = None if ctx.overrides.backend("search_client") else _credential(ctx)
            backend = _azure_backend(ctx, settings, credential)
            if backend is None:
                reason = "search_service_missing"
        if backend is not None and not isinstance(capability, str):
            cloud = ctx.settings.cloud_profile.cloud.value
            azure = ctx.port(PortName.search, backend=backend, cloud=cloud)
            wrapper = FallbackAuthorizedSearch(store, azure=azure, capability=capability)
            azure_enabled = wrapper.azure_enabled
            search = wrapper
            if azure_enabled:
                sink = CompositeIndexSink(store, ctx.port(PortName.index_sink, backend=backend))
                if settings.ensure_index:
                    _register_ensure_index(ctx, settings, credential, vector_dims)
        if reason is not None and ctx.settings.cloud_profile.cloud.value == "government":
            # Never answer a Government caller from an empty in-process fixture in place of
            # Azure: the catalog component reports the reason on /readyz instead.
            _log.warning("azure search unavailable in government (%s); catalog degraded", reason)
            raise ComponentUnavailableError(f"search_{reason}"[:64])
        if reason is not None:
            _log.warning("azure search disabled (%s); the in-process index answers", reason)

    hybrid_reason: str | None = None
    hybrid = False
    if settings.mode == "hybrid":
        composed = _compose_hybrid(ctx, settings, search, sink, azure_enabled)
        if isinstance(composed, str):
            hybrid_reason = composed
            _log.warning("hybrid search not composed (%s); search stays lexical", composed)
        else:
            search, sink = composed
            hybrid = True

    indexer = CatalogIndexer(repository, sink)
    graph = IndexedGraphQuery(repository, search, indexer, refresh_seconds=settings.refresh_seconds)
    ctx.app.state.search_runtime = SearchRuntime(
        provider=provider_name,
        azure_enabled=azure_enabled,
        disabled_reason=reason,
        indexer=indexer,
        _invalidate=graph.invalidate,
        hybrid=hybrid,
        hybrid_reason=hybrid_reason,
    )
    return graph
