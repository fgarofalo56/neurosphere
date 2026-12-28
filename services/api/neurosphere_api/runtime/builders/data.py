"""Data-plane builder (PRP-29 item 7): the stores and readers the read-side routes need.

Components (each reported through ``ctx``; a failure is a reason code, never a value):

========================  =====================================================================
Component                 ``app.state`` keys
========================  =====================================================================
``catalog``               ``catalog_repository``, ``catalog_graph``, ``catalog_review_queue``,
                          ``catalog_clock``
``aggregates``            ``aggregate_reader``
``ledger``                ``ledger_store``
``federation``            ``federation`` (this deployment's cell, served in-process)
``evaluation``            ``evaluation_store``, ``evaluation_pilot_dataset_ids``
``recommendations``       ``recommendation_store``
``agent_matcher``         ``agent_matcher``, ``recommendation_feedback_store`` (optional,
                          PRP-72): ``disabled`` with ``agent_matcher_unavailable`` set to a reason
                          code when search or the catalog is not composed
``audit``                 ``audit_repository`` (with the ``NS_AUDIT_SIEM_*`` export sink when
                          ``audit_siem`` is ok; never blocked by the sink) and
                          ``audit_search_store`` (PRP-40)
``audit_siem``            ``siem_sink_health`` (optional, PRP-40): ``disabled`` for sink
                          ``none``, ``failed`` ``audit_siem_settings_invalid`` on a bad setting
                          and ``audit_siem_build_failed`` on any other build error
``review_router``         ``review_router`` (HITL-backed; also builds and publishes the
                          ``HitlService``)
``replay``                ``trace_reader``, ``replay_payload_policy``
``map``                   ``map_pseudonymizer``, ``map_viewport_limits``
``realtime``              ``app.state.realtime`` through ``configure_realtime``
========================  =====================================================================

Also installed, with no component of their own: ``sandbox_repository`` (``NS_ENV=local`` only,
the sandbox keeps its own emulator database; elsewhere the route answers 503 as before).

Published for the planes builder: ``AUDIT_REPOSITORY``, ``HITL_SERVICE``, ``AGGREGATE_READER``,
``CATALOG_REPOSITORY``.

Containers are never created here (the composition provisions them locally; IaC elsewhere). Names
come from each store's constants, the projection sink names and the ingestion ledger settings, and
``tests/runtime_data`` pins every one of them to the registry in ``neurosphere_core.stores``.

Test fakes enter through ``ctx.overrides.backend(<app.state key>)`` (and ``blob_client`` for the
archive container), so CI composes the whole data plane with no emulator.

Catalog free-text search is composed by ``builders/search.py`` from ``NS_SEARCH_PROVIDER``
(``fixture`` | ``azure``). With the provider unset ``catalog_graph`` still answers
``get``/``neighbors``/``impact`` and fails closed (503 ``search_unavailable``) on ``search``
rather than returning an empty result that looks like "nothing matched".
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Final

import httpx
from neurosphere_core.actions.recheck import PolicyPermissionRechecker
from neurosphere_core.admin.platform import LoadableReviewPolicyRegistry
from neurosphere_core.aggregates import AggregateReader
from neurosphere_core.aggregates.subject import SubjectMetricsReader
from neurosphere_core.audit import AuditRepository
from neurosphere_core.audit.siem import JsonLinesFileSink, SiemExporter, SiemSink, StdoutSink
from neurosphere_core.audit.siem_eventhubs import resolve_namespace
from neurosphere_core.audit.siem_health import SiemSinkHealth
from neurosphere_core.auth.scope import PrincipalPseudonymizer
from neurosphere_core.catalog import CatalogRepository, GraphQuery
from neurosphere_core.catalog.graph import RepositoryGraphQuery
from neurosphere_core.catalog.review_queue import ReviewQueue
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    DependencyTransientError,
    InvalidSchemaError,
)
from neurosphere_core.evaluation.store import EvaluationStore
from neurosphere_core.hitl import DecisionLog, HitlService
from neurosphere_core.ledger import LedgerStore
from neurosphere_core.notifications.hitl import OutboxNotifier
from neurosphere_core.platform.registry import PortName
from neurosphere_core.platform.target import DeploymentTarget
from neurosphere_core.recommendations import RecommendationStore
from neurosphere_core.recommendations.matching import (
    InMemoryFeedbackStore,
    MatchSettings,
)
from neurosphere_core.search.protocol import AuthorizedSearch
from neurosphere_workers.federation import CellRef, CellRegistry, load_peers
from neurosphere_workers.ingestion.wiring import LedgerSettings
from neurosphere_workers.projections.outbox.reader import SINK_AGGREGATES, SINK_CATALOG
from pydantic import Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from neurosphere_api.audit.prescope import PrescopeAuditor
from neurosphere_api.audit.search_store import (
    AuditSearchStore,
    RepositoryAuditSearchStore,
)
from neurosphere_api.authz.dependencies import PRESCOPE_AUDIT_ATTRIBUTE
from neurosphere_api.federation.cache import SummaryCache
from neurosphere_api.federation.client import CellClient, HttpCellClient, InProcessCellClient
from neurosphere_api.federation.service import FederationState, Federator
from neurosphere_api.hitl.ports import RecheckerReviewerAuthorizer
from neurosphere_api.map.dependencies import ViewportLimits
from neurosphere_api.realtime import configure_realtime
from neurosphere_api.recommendations.match_composition import SyncedAgentMatcher, search_and_sync
from neurosphere_api.recommendations.review import ReviewRouter
from neurosphere_api.recommendations.review_hitl import HitlReviewRouter
from neurosphere_api.replay.dependencies import PayloadPolicy
from neurosphere_api.replay.reader import ArchiveTraceReader, TraceReader
from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import (
    AGGREGATE_READER,
    AUDIT_REPOSITORY,
    AUDIT_SEARCH_STORE,
    AUTH_SETTINGS,
    AUTHENTICATOR,
    CATALOG_REPOSITORY,
    HITL_SERVICE,
    POLICY_REPOSITORY,
    PSEUDONYMIZER,
    RECOMMENDATION_STORE,
    REVIEW_POLICIES,
    REVOCATION_CHECKER,
    REVOCATION_HOOKS,
    SCOPE_SOURCE,
    SIEM_SINK_HEALTH,
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
)
from neurosphere_api.runtime.builders.blob import archive_container
from neurosphere_api.runtime.builders.notifications import NOTIFICATIONS
from neurosphere_api.runtime.builders.search import wrap_catalog_for_search
from neurosphere_api.runtime.pseudonym import resolve_pseudonym_key
from neurosphere_api.runtime.settings import AuditSiemSettings, AuthSettings
from neurosphere_api.sandbox.repository import SandboxRepository

__all__ = [
    "AUDIT_CHAIN_CONTAINER",
    "AUDIT_TAIL_CONTAINER",
    "BUILDER",
    "COMPONENTS",
    "EvaluationSettings",
    "FederationSettings",
    "build",
]

COMPONENTS: Final = (
    "catalog",
    "aggregates",
    "ledger",
    "federation",
    "evaluation",
    "recommendations",
    "review_router",
    "replay",
    "map",
    "audit",
    "realtime",
    "audit_siem",
    "agent_matcher",
)

AUDIT_CHAIN_CONTAINER: Final = "audit"
AUDIT_TAIL_CONTAINER: Final = "audit_tail"

#: The containers this module names itself (the rest come from the stores' own constants).
CATALOG_CONTAINER: Final = SINK_CATALOG
AGGREGATES_CONTAINER: Final = SINK_AGGREGATES


class FederationSettings(BaseSettings):
    """``NS_FEDERATION_*``: this deployment's own cell and the merged-summary cache."""

    model_config = SettingsConfigDict(env_prefix="NS_FEDERATION_", frozen=True, extra="forbid")

    cell_id: str = "local"
    #: Cells of other boundaries are never contacted; defaults to ``<cloud>-local``.
    boundary_id: str | None = None
    cache_ttl_seconds: float = 30.0
    #: Ceiling for ``cache_ttl_seconds`` (the cache refuses a larger TTL; hard cap one hour).
    cache_max_ttl_seconds: float = 300.0
    #: JSON file of peer cells plus per-boundary ``allowed_hosts`` (see the admission-and-
    #: federation runbook). Unset: this deployment is a single cell.
    peers_file: Path | None = None

    @field_validator("peers_file", mode="before")
    @classmethod
    def _blank_peers_file_is_unset(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class EvaluationSettings(BaseSettings):
    """``NS_EVALUATION_*``: dataset ids that count as the pilot (empty = rate not estimable)."""

    model_config = SettingsConfigDict(env_prefix="NS_EVALUATION_", frozen=True, extra="forbid")

    pilot_dataset_ids: Annotated[tuple[str, ...], NoDecode] = Field(default=(), max_length=64)

    @field_validator("pilot_dataset_ids", mode="before")
    @classmethod
    def _comma_ids(cls, value: Any) -> Any:
        if isinstance(value, str):
            return tuple(part.strip() for part in value.split(",") if part.strip())
        return value


# -- helpers --------------------------------------------------------------------------------


def _backend[T](ctx: BuildContext, name: str, kind: type[T]) -> T | None:
    """A test-supplied backend of ``kind`` named ``name``; a wrong type is a failure."""
    value = ctx.overrides.backend(name)
    if value is None:
        return None
    if not isinstance(value, kind):
        raise ComponentUnavailableError(f"{name}_override_invalid")
    return value


def _utc_now() -> datetime:
    return datetime.now(UTC)


class _NoSearch:
    """``NS_SEARCH_PROVIDER`` is unset (see the module docstring): fail closed, never empty."""

    async def search(self, *_args: Any, **_kwargs: Any) -> Any:
        raise DependencyTransientError("search is not configured", reason="search_unavailable")


# -- catalog --------------------------------------------------------------------------------


def _catalog(ctx: BuildContext) -> None:
    repository = _backend(ctx, "catalog_repository", CatalogRepository)
    if repository is None:
        repository = ctx.port(PortName.catalog_repository, container=CATALOG_CONTAINER)
    queue = _backend(ctx, "catalog_review_queue", ReviewQueue)
    if queue is None:
        queue = ctx.port(PortName.review_queue)  # the port's default is the review-queue container
    graph = _backend(ctx, "catalog_graph", GraphQuery)
    if graph is None:
        repository, graph = wrap_catalog_for_search(ctx, repository)
    if graph is None:
        graph = RepositoryGraphQuery(repository, _NoSearch())  # type: ignore[arg-type]
    state = ctx.app.state
    state.catalog_repository = repository
    state.catalog_graph = graph
    state.catalog_review_queue = queue
    state.catalog_clock = _utc_now
    ctx.publish(CATALOG_REPOSITORY, repository)


# -- aggregates, ledger ---------------------------------------------------------------------


def _aggregates(ctx: BuildContext) -> None:
    reader = _backend(ctx, "aggregate_reader", AggregateReader)
    if reader is None:
        reader = ctx.port(PortName.aggregate_store, container=AGGREGATES_CONTAINER)
    ctx.app.state.aggregate_reader = reader
    ctx.publish(AGGREGATE_READER, reader)


def _ledger(ctx: BuildContext) -> None:
    store = _backend(ctx, "ledger_store", LedgerStore)
    if store is None:
        try:
            container = LedgerSettings().ledger_container
        except ValidationError:
            raise ComponentUnavailableError("ledger_settings_invalid") from None
        store = ctx.port(PortName.ledger_store, container=container)
    ctx.app.state.ledger_store = store


# -- federation -----------------------------------------------------------------------------


def _federation(ctx: BuildContext) -> None:
    try:
        conf = FederationSettings()
    except ValidationError:
        raise ComponentUnavailableError("federation_settings_invalid") from None
    authenticator = ctx.shared(AUTHENTICATOR)
    scope_source = ctx.shared(SCOPE_SOURCE)
    reader = ctx.shared(AGGREGATE_READER)
    if not isinstance(reader, AggregateReader):
        raise ComponentUnavailableError("aggregate_reader_unavailable")
    cloud = ctx.settings.cloud_profile.cloud.value
    if cloud not in ("commercial", "government"):
        raise ComponentUnavailableError("federation_cloud_invalid")
    boundary = conf.boundary_id or f"{cloud}-local"
    try:
        # The endpoint is never contacted: the local cell is served in-process.
        cell = CellRef(
            cell_id=conf.cell_id,
            cloud=cloud,  # type: ignore[arg-type]
            boundary_id=boundary,
            endpoint="https://local-cell.invalid/",
        )
        peers = _load_peers(conf, cell)
        registry = CellRegistry(cells=(cell, *peers))
        cache = SummaryCache(conf.cache_ttl_seconds, max_ttl_seconds=conf.cache_max_ttl_seconds)
    except (ValidationError, ValueError, OSError):
        raise ComponentUnavailableError("federation_settings_invalid") from None
    clients: dict[str, CellClient] = {
        cell.cell_id: InProcessCellClient(
            authenticator=authenticator, scope_source=scope_source, reader=reader
        )
    }
    if peers:
        http = _backend(ctx, "federation_http_client", httpx.AsyncClient)
        if http is None:
            # One shared pool; redirects are never followed so the bearer is never re-sent.
            http = httpx.AsyncClient(follow_redirects=False)
            ctx.on_shutdown(http.aclose)
        peer_client = HttpCellClient(http)
        clients.update({peer.cell_id: peer_client for peer in peers})
    ctx.app.state.federation = FederationState(
        federator=Federator(
            serving_cloud=cell.cloud,
            boundary_id=boundary,
            registry=registry,
            clients=clients,
        ),
        cache=cache,
        local_cell=cell,
    )


def _load_peers(conf: FederationSettings, local: CellRef) -> tuple[CellRef, ...]:
    if conf.peers_file is None:
        return ()
    return load_peers(conf.peers_file, serving_cloud=local.cloud, local_cell_id=local.cell_id)


# -- evaluation, recommendations ------------------------------------------------------------


def _evaluation(ctx: BuildContext) -> None:
    try:
        pilot = EvaluationSettings().pilot_dataset_ids
    except ValidationError:
        raise ComponentUnavailableError("evaluation_settings_invalid") from None
    store = _backend(ctx, "evaluation_store", EvaluationStore)
    if store is None:
        store = ctx.port(PortName.evaluation_store)
    ctx.app.state.evaluation_store = store
    ctx.app.state.evaluation_pilot_dataset_ids = frozenset(pilot)


def _recommendations(ctx: BuildContext) -> None:
    store = _backend(ctx, "recommendation_store", RecommendationStore)
    if store is None:
        store = ctx.port(PortName.recommendation_store)
    ctx.app.state.recommendation_store = store  # request-time dependencies read app.state
    ctx.publish(RECOMMENDATION_STORE, store)


def _agent_matcher(ctx: BuildContext) -> None:
    """PRP-72: the agent and tool matcher over the composed search, graph and aggregates.

    Optional: with no search or no catalog the component is ``disabled`` and
    ``app.state.agent_matcher_unavailable`` carries the reason code the route answers with.
    Telemetry is optional too: without a subject reader the telemetry signals are unobserved.
    """
    state = ctx.app.state
    state.agent_matcher = None
    state.agent_matcher_unavailable = None
    graph = getattr(state, "catalog_graph", None)
    if graph is None:
        state.agent_matcher_unavailable = "catalog_unavailable"
        ctx.disabled("agent_matcher")
        return
    sync = None
    search = ctx.overrides.backend("agent_match_search")
    if search is not None:
        if not isinstance(search, AuthorizedSearch):
            ctx.failed("agent_matcher", "agent_match_search_override_invalid")
            return
    else:
        composed = search_and_sync(graph)
        if composed is None:
            state.agent_matcher_unavailable = "search_unavailable"
            ctx.disabled("agent_matcher")
            return
        search, sync = composed
    try:
        settings = MatchSettings()
        store = _backend(ctx, "recommendation_feedback_store", InMemoryFeedbackStore)
        if store is None:
            store = ctx.port(ApiPortName.feedback_store, ttl_days=settings.feedback_ttl_days)
    except ValidationError:
        ctx.failed("agent_matcher", "match_settings_invalid")
        return
    except ComponentUnavailableError as exc:
        ctx.failed("agent_matcher", exc.reason)
        return
    reader = getattr(state, "aggregate_reader", None)
    state.recommendation_feedback_store = store
    state.agent_matcher = SyncedAgentMatcher(
        search,
        graph,
        store,
        subjects=reader if isinstance(reader, SubjectMetricsReader) else None,
        settings=settings,
        sync=sync,
    )
    ctx.ok("agent_matcher")


# -- audit, HITL review router --------------------------------------------------------------


_log = logging.getLogger("neurosphere_api.runtime")
_SIEM_INVALID: Final = "audit_siem_settings_invalid"
#: The sink's client or credential raised something unexpected while it was built (#439).
_SIEM_BUILD_FAILED: Final = "audit_siem_build_failed"


def _eventhubs_sink(ctx: BuildContext, conf: AuditSiemSettings) -> SiemSink:
    """The Event Hubs sink (PRP-40): managed identity outside ``NS_ENV=local``, never a key.

    ``ctx.overrides.backend("audit_siem_producer")`` supplies a fake producer in tests. The
    namespace is resolved against this deployment's ``CloudProfile`` only, so a host from the
    other cloud is refused (``audit_siem_settings_invalid``), never sent to. Azure only.
    """
    if ctx.settings.platform is not DeploymentTarget.AZURE:
        raise ComponentUnavailableError(_SIEM_INVALID)
    producer: Any = ctx.overrides.backend("audit_siem_producer")
    if producer is not None:
        return ctx.port(PortName.siem_sink, producer=producer)
    local = ctx.settings.env == "local"
    namespace: str | None = None
    if conf.eventhubs_namespace is not None:
        try:
            namespace = resolve_namespace(ctx.settings.cloud_profile, conf.eventhubs_namespace)
        except ValueError:
            raise ComponentUnavailableError(_SIEM_INVALID) from None
    elif not local:
        raise ComponentUnavailableError(_SIEM_INVALID)
    hub = conf.eventhubs_name
    if hub is None:  # pragma: no cover - the settings validator requires it
        raise ComponentUnavailableError(_SIEM_INVALID)
    credential = None
    if not local and conf.eventhubs_client_id is not None:
        credential = ctx.lifetime.register(
            ctx.port(
                ApiPortName.credential,
                authority=ctx.settings.cloud_profile.login_host,
                managed_identity_client_id=conf.eventhubs_client_id,
            )
        )
    try:
        # Registered with the composition lifetime: closed at app shutdown.
        client = ctx.port(
            ApiPortName.eventhub_producer,
            eventhub_name=hub,
            namespace=namespace,
            credential=credential,
        )
    except (InvalidSchemaError, CapabilityUnavailableError):
        raise ComponentUnavailableError(_SIEM_INVALID) from None
    return ctx.port(PortName.siem_sink, producer=client)


def _kafka_sink(ctx: BuildContext) -> SiemSink:
    """The platform's registered sink (PRP-92), configured by ``NS_KAFKA_*``; never on Azure.

    ``ctx.port`` hands the adapter the composition lifetime, so the sink is closed at shutdown.
    Every build failure is the one component reason: the adapter's detail is not repeated.
    """
    if ctx.settings.platform is DeploymentTarget.AZURE:
        raise ComponentUnavailableError(_SIEM_INVALID)
    try:
        return ctx.port(PortName.siem_sink)
    except ComponentUnavailableError:
        raise ComponentUnavailableError(_SIEM_INVALID) from None


def _siem_exporter(ctx: BuildContext) -> SiemExporter | None:
    """``NS_AUDIT_SIEM_*``: the configured sink, or ``None`` (the default, no export).

    Reports ``audit_siem`` and publishes ``SIEM_SINK_HEALTH`` in every outcome, so the status
    route can always say what is configured. A failure here never fails the ``audit`` component.
    """
    try:
        conf = AuditSiemSettings()
    except ValidationError:
        _publish_siem_health(ctx, SiemSinkHealth("unknown", state="failed", reason=_SIEM_INVALID))
        ctx.failed("audit_siem", _SIEM_INVALID)
        return None
    if conf.sink == "none":
        _publish_siem_health(ctx, SiemSinkHealth("none", state="disabled"))
        ctx.disabled("audit_siem")
        return None
    sink: SiemSink
    try:
        if conf.sink == "stdout":
            sink = StdoutSink()
        elif conf.sink == "file" and conf.file_path is not None:
            sink = JsonLinesFileSink(conf.file_path)
        elif conf.sink == "eventhubs":
            sink = _eventhubs_sink(ctx, conf)
        elif conf.sink == "kafka":
            sink = _kafka_sink(ctx)
        else:  # pragma: no cover - the settings validators refuse every other combination
            raise ComponentUnavailableError(_SIEM_INVALID)
    except ComponentUnavailableError as exc:
        _publish_siem_health(ctx, SiemSinkHealth(conf.sink, state="failed", reason=exc.reason))
        ctx.failed("audit_siem", exc.reason)
        return None
    except Exception as exc:
        _log.error("audit SIEM sink could not be built: %s", type(exc).__name__)
        _publish_siem_health(
            ctx, SiemSinkHealth(conf.sink, state="failed", reason=_SIEM_BUILD_FAILED)
        )
        ctx.failed("audit_siem", _SIEM_BUILD_FAILED)
        return None
    health = SiemSinkHealth(conf.sink)
    _publish_siem_health(ctx, health)
    ctx.ok("audit_siem")
    return SiemExporter([sink], health=health)


def _publish_siem_health(ctx: BuildContext, health: SiemSinkHealth) -> None:
    ctx.app.state.siem_sink_health = health
    ctx.publish(SIEM_SINK_HEALTH, health)


def _audit(ctx: BuildContext, exporter: SiemExporter | None) -> None:
    repository = _backend(ctx, "audit_repository", AuditRepository)
    search: AuditSearchStore
    if repository is None:
        repository = AuditRepository(
            ctx.port(
                PortName.audit_store,
                container=AUDIT_CHAIN_CONTAINER,
                tail_container=AUDIT_TAIL_CONTAINER,
            ),
            exporter=exporter,
        )
        # PRP-40: search reads the same container with its own parameterized queries.
        search = ctx.port(ApiPortName.audit_search_store, container=AUDIT_CHAIN_CONTAINER)
    else:
        search = _backend(ctx, "audit_search_store", AuditSearchStore) or (
            RepositoryAuditSearchStore(repository)
        )
    ctx.app.state.audit_repository = repository
    ctx.publish(AUDIT_REPOSITORY, repository)
    ctx.app.state.audit_search_store = search
    ctx.publish(AUDIT_SEARCH_STORE, search)
    _install_prescope_audit(ctx, exporter)


def _install_prescope_audit(ctx: BuildContext, exporter: SiemExporter | None) -> None:
    """PRP-40 item 5: the pre-scope audit hook ``authz.dependencies`` calls on a failure.

    Needs the composed pseudonymizer and customer binding (absent when authz is overridden:
    then there is no hook, as before). The repository is read per call from ``app.state``.
    """
    pseudonymizer = ctx.maybe_shared(PSEUDONYMIZER)
    auth = ctx.maybe_shared(AUTH_SETTINGS)
    customer = auth.resolved_customer_id(ctx.settings.env) if auth is not None else None
    if pseudonymizer is None or customer is None:
        return
    app = ctx.app

    def repository() -> AuditRepository | None:
        current = getattr(app.state, "audit_repository", None)
        return current if isinstance(current, AuditRepository) else None

    setattr(
        app.state,
        PRESCOPE_AUDIT_ATTRIBUTE,
        PrescopeAuditor(
            repository=repository,
            pseudonymizer=pseudonymizer,
            customer_id=customer,
            exporter=exporter,
        ),
    )


def _hitl_service(ctx: BuildContext) -> HitlService:
    override = _backend(ctx, "hitl_service", HitlService)
    if override is not None:
        return override
    audit = ctx.shared(AUDIT_REPOSITORY)
    policies = ctx.shared(POLICY_REPOSITORY)
    revocation = ctx.shared(REVOCATION_CHECKER)
    # Resolved before the review-policy registry is published: an unavailable store publishes none.
    hitl_store = ctx.port(PortName.hitl_store)
    decision_store = ctx.port(PortName.decision_store)
    clock: Callable[[], float] = ctx.overrides.clock or time.time

    def now() -> datetime:
        return datetime.fromtimestamp(clock(), UTC)

    rechecker = PolicyPermissionRechecker(
        cloud=ctx.settings.cloud_profile.cloud,
        policy_repository=policies,
        revocation_checker=revocation,
        clock=now,
    )
    # PRP-44: one loadable registry, shared with the action plane; the admin_platform builder
    # applies the stored review policy to it at startup (defaults until then).
    review_policies = LoadableReviewPolicyRegistry()
    ctx.publish(REVIEW_POLICIES, review_policies)
    return HitlService(
        hitl_store,
        DecisionLog(audit, decision_store),
        audit,
        review_policies,
        RecheckerReviewerAuthorizer(rechecker),
        notifiers=_outbox_notifiers(ctx),
    )


def _outbox_notifiers(ctx: BuildContext) -> tuple[OutboxNotifier, ...]:
    """PRP-107: the outbox notifier when the notifications builder produced one (else none)."""
    plane = ctx.maybe_shared(NOTIFICATIONS)
    return (plane.notifier,) if plane is not None else ()


def _review_router(ctx: BuildContext) -> None:
    supplied = _backend(ctx, "review_router", ReviewRouter)
    service: HitlService | None
    try:
        service = _hitl_service(ctx)
    except ComponentUnavailableError:
        if supplied is None:
            raise
        service = None  # the planes builder reports its own ``hitl`` component
    if service is not None:
        ctx.publish(HITL_SERVICE, service)
    if supplied is not None:
        ctx.app.state.review_router = supplied
    elif service is not None:
        ctx.app.state.review_router = HitlReviewRouter(service)


# -- replay ---------------------------------------------------------------------------------


def _replay(ctx: BuildContext) -> None:
    reader = _backend(ctx, "trace_reader", TraceReader)
    if reader is None:
        reader = ArchiveTraceReader(archive_container(ctx))  # type: ignore[arg-type]
    ctx.app.state.trace_reader = reader
    ctx.app.state.replay_payload_policy = PayloadPolicy()  # bodies off unless a deployment opts in


# -- map, realtime --------------------------------------------------------------------------


def _pseudonymizer(ctx: BuildContext) -> PrincipalPseudonymizer:
    shared = ctx.maybe_shared(PSEUDONYMIZER)
    if shared is not None:
        return shared
    auth: AuthSettings = ctx.maybe_shared(AUTH_SETTINGS) or ctx.auth_settings()
    try:
        return PrincipalPseudonymizer(resolve_pseudonym_key(auth, env=ctx.settings.env))
    except InvalidSchemaError as exc:
        raise ComponentUnavailableError(exc.reason or "pseudonym_key_invalid") from None


def _map(ctx: BuildContext) -> None:
    state = ctx.app.state
    for key, reason in (
        ("catalog_graph", "catalog_graph_unavailable"),
        ("catalog_repository", "catalog_repository_unavailable"),
        ("aggregate_reader", "aggregate_reader_unavailable"),
    ):
        if getattr(state, key, None) is None:
            raise ComponentUnavailableError(reason)
    state.map_pseudonymizer = _pseudonymizer(ctx)
    state.map_viewport_limits = ViewportLimits()


def _realtime(ctx: BuildContext) -> None:
    reader = ctx.shared(AGGREGATE_READER)
    if not isinstance(reader, AggregateReader):
        raise ComponentUnavailableError("aggregate_reader_unavailable")
    clock: Callable[[], float] = ctx.overrides.clock or time.time
    try:
        registry = configure_realtime(ctx.app, aggregate_reader=reader, clock=clock)
    except (ValidationError, InvalidSchemaError):
        raise ComponentUnavailableError("realtime_settings_invalid") from None
    hooks = ctx.maybe_shared(REVOCATION_HOOKS)
    if hooks is not None:
        hooks.register_push_registry("websocket", registry)


# -- sandbox --------------------------------------------------------------------------------


def _sandbox(ctx: BuildContext) -> None:
    """Best effort and local only: failure leaves the lazy 503 behaviour of the sandbox router."""
    repository: object | None = ctx.overrides.backend("sandbox_repository")
    if isinstance(repository, SandboxRepository):
        ctx.app.state.sandbox_repository = repository
        return
    if ctx.settings.env != "local":
        return
    try:
        store = ctx.port(ApiPortName.sandbox_store)
    except ComponentUnavailableError:
        return
    ctx.app.state.sandbox_repository = SandboxRepository(store)


def build(ctx: BuildContext) -> None:
    ctx.attempt("catalog", lambda: _catalog(ctx))
    ctx.attempt("aggregates", lambda: _aggregates(ctx))
    ctx.attempt("ledger", lambda: _ledger(ctx))
    ctx.attempt("evaluation", lambda: _evaluation(ctx))
    ctx.attempt("recommendations", lambda: _recommendations(ctx))
    _agent_matcher(ctx)
    exporter = _siem_exporter(ctx)
    ctx.attempt("audit", lambda: _audit(ctx, exporter))
    ctx.attempt("replay", lambda: _replay(ctx))
    ctx.attempt("federation", lambda: _federation(ctx))
    ctx.attempt("review_router", lambda: _review_router(ctx))
    ctx.attempt("map", lambda: _map(ctx))
    ctx.attempt("realtime", lambda: _realtime(ctx))
    _sandbox(ctx)


BUILDER: Final = BuilderSpec("data", COMPONENTS, build)
