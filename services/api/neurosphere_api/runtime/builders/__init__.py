"""Builder interface of the composition root (PRP-29 C5). Stable: items 7 and 8 fill
``data.py``, ``planes.py``, ``copilot.py`` and ``mcp.py`` without editing any other runtime file.

Builder modules
---------------
Each builder module defines three names::

    COMPONENTS: Final = ("catalog", "aggregates", ...)   # components this module reports
    def build(ctx: BuildContext) -> None: ...             # synchronous; no network I/O
    BUILDER: Final = BuilderSpec("data", COMPONENTS, build)

:func:`default_builders` returns the fixed order (the ``routers.py`` hook pattern)::

    authz -> data -> planes -> copilot -> mcp -> gateway -> edge -> lifecycle

so a builder may consume anything an EARLIER builder published. ``compose_app(...,
builders=...)`` accepts any sequence of :class:`BuilderSpec` (tests pass stubs for components
whose real builder does not exist yet). Two builders may not claim the same component.

Reporting status
----------------
A builder reports every component in its ``COMPONENTS`` (and only those) through ``ctx``:

* ``ctx.ok(name)`` after the component is installed on ``app.state``;
* ``ctx.failed(name, reason)`` with a reason code ``[a-z][a-z0-9_]{0,63}`` (never a value);
* ``ctx.disabled(name)`` for an OPTIONAL component that is deliberately off;
* ``ctx.not_built(name)`` (placeholders).

``ctx.attempt(name, fn)`` runs ``fn()``, reports ``ok`` and returns its value, or reports
``failed`` with :class:`ComponentUnavailableError`'s reason and returns ``None``. Anything a builder
leaves unreported becomes ``not_built``; an unexpected exception from ``build`` marks every
unreported component of that builder ``failed("build_error")`` (logged by type only).

Build context
-------------
* ``ctx.app``, ``ctx.settings`` (core ``Settings``: ``env``, ``cloud_profile``),
  ``ctx.overrides`` (:class:`~neurosphere_api.runtime.overrides.CompositionOverrides`; production
  passes none), ``ctx.environ``.
* ``ctx.auth_settings()`` / ``ctx.store_settings()``: the ``NS_AUTH_`` / ``NS_STORE_`` settings,
  read once; invalid -> ``ComponentUnavailableError`` with reason ``auth_settings_invalid`` or
  ``store_settings_invalid``.
* ``ctx.backends`` / ``ctx.port(name, **options)`` (PRP-87): the ``Backends`` of the active
  ``NS_PLATFORM`` and the one way a builder obtains a store, client or credential. ``name`` is a
  core ``PortName`` or an API-local ``ApiPortName``; ``options`` are the constructor arguments the
  builder passes today. An unavailable port raises ``ComponentUnavailableError`` carrying the
  port's reason code (``platform_backend_missing`` when no backend serves it on this platform).
* ``ctx.cosmos_client()``: the ONE shared aio Cosmos client (``overrides.cosmos_client_factory``
  or ``neurosphere_core.clients.create_cosmos_client``; owned by the Azure provider and the
  composition lifetime, closed at shutdown). Not configured ->
  ``ComponentUnavailableError("cosmos_unconfigured")``; off Azure ->
  ``ComponentUnavailableError("platform_backend_missing")`` without building anything.
  ``ctx.cosmos_database()`` is the ``NS_STORE_DATABASE`` database proxy. Container names and keys
  come from ``neurosphere_core.stores`` (the registry); builders never create containers (the
  composition does that once, only when ``NS_ENV=local``).
* ``ctx.lifetime``: a ``ClientLifetime`` for anything else that must be closed at shutdown.
* ``ctx.on_startup(hook)`` / ``ctx.on_shutdown(hook)``: async hooks run in the app lifespan
  (after the Cosmos container step). A failing startup hook marks this builder's ``ok``
  components ``failed("startup_failed")``.

Shared objects
--------------
``ctx.publish(KEY, obj)`` makes an object available to later builders; ``ctx.shared(KEY)`` reads
it or raises ``ComponentUnavailableError("<key>_unavailable")``; ``ctx.maybe_shared(KEY)`` returns
``None`` instead. Keys are typed :class:`SharedKey` constants. Declared here:

Key                        Object                                                     By
``AUTH_SETTINGS``          ``AuthSettings`` (tenant, audiences, customer binding)     authz
``AUTHENTICATOR``          the installed ``TokenAuthenticator`` (``JwtValidator``)    authz
``SCOPE_SOURCE``           the installed ``ScopeSource`` (the composed deriver)       authz
``SCOPE_DERIVER``          the composed ``ScopeDeriver`` (absent when overridden)     authz
``PSEUDONYMIZER``          ``PrincipalPseudonymizer`` (same key as the deriver)       authz
``POLICY_REPOSITORY``      ``PolicyRepository`` (Cosmos ``policy``)                   authz
``REVOCATION_STORE``       ``RevocationStore`` (Cosmos ``revocations``)               authz
``REVOCATION_CHECKER``     ``CachedRevocationChecker`` used by the deriver            authz
``REVOCATION_HOOKS``       ``RevocationHookRegistry`` (checker + deriver invalidators) authz
``CLAIM_ROLE_MAPPING``     parsed ``ClaimRoleMapping`` (absent when unset, PRP-138)    authz
``AUDIT_REPOSITORY``       ``AuditRepository`` (Cosmos ``audit``/``audit_tail``)      data
``HITL_SERVICE``           ``HitlService`` (HITL store + decision log)                data
``AGGREGATE_READER``       the aggregate reader installed on ``app.state``            data
``CATALOG_REPOSITORY``     the catalog repository installed on ``app.state``          data
``ACTION_SERVICE``         the ONE ``ActionService`` (buttons, chat and MCP share it)  planes
``SIEM_SINK_HEALTH``       ``SiemSinkHealth`` of the audit SIEM sink (PRP-40)          data
``REVIEW_POLICIES``        ``LoadableReviewPolicyRegistry`` (PRP-44; stored policy)    data
``DOMAIN_REGISTRY``        ``DomainRegistry`` (PRP-44; identity domain check)          admin_plat.
``RECOMMENDATION_STORE``   ``RecommendationStore`` (also on ``app.state``, PRP-51)         data
``AUDIT_SEARCH_STORE``     ``AuditSearchStore`` over the ``audit`` container (PRP-40)  data

A builder may declare further keys in its own module; later builders import them from there.

Override backends
-----------------
``ctx.overrides.backend(name)`` returns a named prebuilt backend from test code (``None`` in
production). Builders should accept one per store they build, named after its ``app.state``
key (``"audit_repository"``, ``"trace_reader"``, ``"intent_store"``...), so CI tests compose with
fakes and no emulator.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, TypeVar, cast

from fastapi import FastAPI
from neurosphere_core.cloud import Settings
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.registry import BackendContext
from pydantic import ValidationError
from pydantic_settings import BaseSettings

from neurosphere_api.runtime.overrides import CompositionOverrides
from neurosphere_api.runtime.settings import AuthSettings, StoreSettings
from neurosphere_api.runtime.status import ComponentRegistry

if TYPE_CHECKING:
    from neurosphere_core.actions import ActionService
    from neurosphere_core.admin.platform import DomainRegistry, LoadableReviewPolicyRegistry
    from neurosphere_core.audit import AuditRepository
    from neurosphere_core.audit.siem_health import SiemSinkHealth
    from neurosphere_core.auth.revocation import (
        CachedRevocationChecker,
        RevocationHookRegistry,
        RevocationStore,
    )
    from neurosphere_core.auth.scope import (
        ClaimRoleMapping,
        PolicyRepository,
        PrincipalPseudonymizer,
        ScopeDeriver,
    )
    from neurosphere_core.clients import ClientLifetime
    from neurosphere_core.hitl import HitlService
    from neurosphere_core.recommendations import RecommendationStore

    from neurosphere_api.audit.search_store import AuditSearchStore
    from neurosphere_api.authz import ScopeSource, TokenAuthenticator
    from neurosphere_api.runtime.backends import AnyPort, ApiBackends

#: Module-level type variable: CodeQL reads a PEP 695 ``[T]`` used inside ``cast(T, ...)`` as
#: an uninitialized local (py/uninitialized-local-variable, which fails the PR).
_T = TypeVar("_T")

__all__ = [
    "ACTION_SERVICE",
    "AGGREGATE_READER",
    "AUDIT_REPOSITORY",
    "AUDIT_SEARCH_STORE",
    "AUTHENTICATOR",
    "AUTH_SETTINGS",
    "CATALOG_REPOSITORY",
    "CLAIM_ROLE_MAPPING",
    "DOMAIN_REGISTRY",
    "HITL_SERVICE",
    "POLICY_REPOSITORY",
    "PSEUDONYMIZER",
    "RECOMMENDATION_STORE",
    "REVIEW_POLICIES",
    "REVOCATION_CHECKER",
    "REVOCATION_HOOKS",
    "REVOCATION_STORE",
    "SCOPE_DERIVER",
    "SCOPE_SOURCE",
    "SIEM_SINK_HEALTH",
    "BuildContext",
    "BuilderSpec",
    "ComponentUnavailableError",
    "CompositionState",
    "SharedKey",
    "StartupHook",
    "default_builders",
]

_log = logging.getLogger("neurosphere_api.runtime")

StartupHook = Callable[[], Awaitable[None]]


class ComponentUnavailableError(Exception):
    """Raised inside a builder: the component cannot be built, for ``reason`` (a code)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class SharedKey[T]:
    """Typed name of an object one builder publishes for later builders."""

    name: str


AUTH_SETTINGS: Final[SharedKey[AuthSettings]] = SharedKey("auth_settings")
AUTHENTICATOR: Final[SharedKey[TokenAuthenticator]] = SharedKey("authenticator")
SCOPE_SOURCE: Final[SharedKey[ScopeSource]] = SharedKey("scope_source")
SCOPE_DERIVER: Final[SharedKey[ScopeDeriver]] = SharedKey("scope_deriver")
PSEUDONYMIZER: Final[SharedKey[PrincipalPseudonymizer]] = SharedKey("pseudonymizer")
POLICY_REPOSITORY: Final[SharedKey[PolicyRepository]] = SharedKey("policy_repository")
REVOCATION_STORE: Final[SharedKey[RevocationStore]] = SharedKey("revocation_store")
REVOCATION_CHECKER: Final[SharedKey[CachedRevocationChecker]] = SharedKey("revocation_checker")
REVOCATION_HOOKS: Final[SharedKey[RevocationHookRegistry]] = SharedKey("revocation_hooks")
AUDIT_REPOSITORY: Final[SharedKey[AuditRepository]] = SharedKey("audit_repository")
HITL_SERVICE: Final[SharedKey[HitlService]] = SharedKey("hitl_service")
AGGREGATE_READER: Final[SharedKey[object]] = SharedKey("aggregate_reader")
CATALOG_REPOSITORY: Final[SharedKey[object]] = SharedKey("catalog_repository")
ACTION_SERVICE: Final[SharedKey[ActionService]] = SharedKey("action_service")
SIEM_SINK_HEALTH: Final[SharedKey[SiemSinkHealth]] = SharedKey("siem_sink_health")
AUDIT_SEARCH_STORE: Final[SharedKey[AuditSearchStore]] = SharedKey("audit_search_store")
REVIEW_POLICIES: Final[SharedKey[LoadableReviewPolicyRegistry]] = SharedKey("review_policies")
DOMAIN_REGISTRY: Final[SharedKey[DomainRegistry]] = SharedKey("domain_registry")
RECOMMENDATION_STORE: Final[SharedKey[RecommendationStore]] = SharedKey("recommendation_store")
CLAIM_ROLE_MAPPING: Final[SharedKey[ClaimRoleMapping]] = SharedKey("claim_role_mapping")


@dataclass(frozen=True, slots=True)
class BuilderSpec:
    """One builder: a name, the components it reports, and its ``build`` function."""

    name: str
    components: tuple[str, ...]
    build: Callable[[BuildContext], None]


@dataclass(slots=True)
class CompositionState:
    """Everything builders share. Created by ``compose_app``; builders use ``BuildContext``."""

    app: FastAPI
    settings: Settings
    overrides: CompositionOverrides
    registry: ComponentRegistry
    environ: Mapping[str, str]
    lifetime: ClientLifetime
    #: Builds the Cosmos client from settings (``compose_app`` sets it; overrides win).
    cosmos_factory: Callable[[], Any] | None = None
    shared: dict[str, object] = field(default_factory=dict)
    owners: dict[str, str] = field(default_factory=dict)
    startup: list[tuple[str, StartupHook]] = field(default_factory=list)
    shutdown: list[StartupHook] = field(default_factory=list)
    #: The active platform's backends; ``compose_app`` selects them, a hand-made state gets them
    #: on first use. Held here, never on ``app.state``.
    backends: ApiBackends | None = None
    _auth: AuthSettings | None = None
    _store: StoreSettings | None = None
    _settings_errors: set[str] = field(default_factory=set)

    def auth_settings(self) -> AuthSettings:
        if self._auth is None:
            self._auth = self._load("auth_settings_invalid", AuthSettings)
        return self._auth

    def store_settings(self) -> StoreSettings:
        if self._store is None:
            self._store = self._load("store_settings_invalid", StoreSettings)
        return self._store

    def _load[S: BaseSettings](self, reason: str, model: type[S]) -> S:
        if reason in self._settings_errors:
            raise ComponentUnavailableError(reason)
        try:
            return model()
        except ValidationError:
            self._settings_errors.add(reason)
            raise ComponentUnavailableError(reason) from None

    def get_backends(self) -> ApiBackends:
        if self.backends is None:
            # Local import: ``runtime.backends`` imports this module (import cycle).
            from neurosphere_api.runtime.backends import select_backends

            self.backends = select_backends(self.settings, self.overrides)
        return self.backends

    def cosmos_client(self) -> Any:
        """The Azure provider's shared client; off Azure, ``platform_backend_missing``."""
        azure = self.get_backends().azure
        if azure is None:
            raise ComponentUnavailableError("platform_backend_missing")
        return azure.cosmos_client(self.cosmos_factory)

    def backend_context(self, options: Mapping[str, Any]) -> BackendContext:
        """The context one ``ctx.port`` call hands its factory."""
        # Local imports: ``runtime.backends`` imports this module (import cycle).
        from neurosphere_core.platform.azure import AzureBackendContext

        from neurosphere_api.runtime.backends import ApiBackendContext

        frozen = MappingProxyType(dict(options))
        if self.get_backends().azure is None:
            return ApiBackendContext(
                settings=self.settings,
                platform_profile=self.settings.platform_profile,
                environ=self.environ,
                lifetime=self.lifetime,
                options=frozen,
            )
        return AzureBackendContext(
            settings=self.settings,
            platform_profile=self.settings.platform_profile,
            environ=self.environ,
            lifetime=self.lifetime,
            options=frozen,
            cosmos_client=self.cosmos_client,
            database_name=self._database_name,
        )

    def _database_name(self) -> str:
        return self.store_settings().database


class BuildContext:
    """The view of :class:`CompositionState` handed to one builder (see module docstring)."""

    def __init__(self, state: CompositionState, spec: BuilderSpec) -> None:
        self._state = state
        self._spec = spec

    # -- environment -------------------------------------------------------------------------

    @property
    def app(self) -> FastAPI:
        return self._state.app

    @property
    def settings(self) -> Settings:
        return self._state.settings

    @property
    def overrides(self) -> CompositionOverrides:
        return self._state.overrides

    @property
    def environ(self) -> Mapping[str, str]:
        return self._state.environ

    @property
    def lifetime(self) -> ClientLifetime:
        return self._state.lifetime

    @property
    def components(self) -> tuple[str, ...]:
        return self._spec.components

    def auth_settings(self) -> AuthSettings:
        return self._state.auth_settings()

    def store_settings(self) -> StoreSettings:
        return self._state.store_settings()

    @property
    def backends(self) -> ApiBackends:
        """The ``Backends`` of the active ``NS_PLATFORM`` (PRP-87)."""
        return self._state.get_backends()

    def port(self, name: AnyPort, **options: Any) -> Any:
        """Build the port ``name`` (a core ``PortName`` or an ``ApiPortName``) with ``options``.

        ``ComponentUnavailableError`` carries the port's reason code: ``platform_backend_missing``
        when no backend serves it on this platform, or the provider's own (for example
        ``cosmos_unconfigured``).
        """
        state = self._state
        try:
            return state.get_backends().create(name, state.backend_context(options))
        except PortUnavailableError as exc:
            raise ComponentUnavailableError(exc.reason or "platform_backend_missing") from None

    def cosmos_client(self) -> Any:
        """The shared aio Cosmos client; ``ComponentUnavailableError("cosmos_unconfigured")``."""
        return self._state.cosmos_client()

    def cosmos_database(self) -> Any:
        """``NS_STORE_DATABASE`` on the shared client."""
        return self.cosmos_client().get_database_client(self.store_settings().database)

    # -- status ------------------------------------------------------------------------------

    def _own(self, name: str) -> str:
        if name not in self._spec.components:
            raise ValueError(f"builder {self._spec.name} does not own component {name}")
        return name

    def ok(self, name: str) -> None:
        self._state.registry.ok(self._own(name))

    def failed(self, name: str, reason: str) -> None:
        self._state.registry.failed(self._own(name), reason)
        _log.warning("component %s failed: %s", name, reason)

    def disabled(self, name: str) -> None:
        self._state.registry.disabled(self._own(name))

    def not_built(self, name: str) -> None:
        self._state.registry.not_built(self._own(name))

    def attempt[T](self, name: str, fn: Callable[[], T]) -> T | None:
        """Run ``fn``; ``ok`` and its value, or ``failed(reason)`` and ``None``."""
        try:
            value = fn()
        except ComponentUnavailableError as exc:
            self.failed(name, exc.reason)
            return None
        self.ok(name)
        return value

    # -- shared objects and lifespan hooks ---------------------------------------------------

    def publish[T](self, key: SharedKey[T], value: T) -> None:
        if key.name in self._state.shared:
            raise ValueError(f"shared object already published: {key.name}")
        self._state.shared[key.name] = value

    def shared(self, key: SharedKey[_T]) -> _T:
        if key.name not in self._state.shared:
            raise ComponentUnavailableError(f"{key.name}_unavailable")
        return cast(_T, self._state.shared[key.name])

    def maybe_shared(self, key: SharedKey[_T]) -> _T | None:
        return cast(_T | None, self._state.shared.get(key.name))

    def on_startup(self, hook: StartupHook) -> None:
        self._state.startup.append((self._spec.name, hook))

    def on_shutdown(self, hook: StartupHook) -> None:
        self._state.shutdown.append(hook)


def default_builders() -> tuple[BuilderSpec, ...]:
    """The production order. Local imports keep builder modules out of import time."""
    from neurosphere_api.runtime.builders import (
        admin,
        admin_connectors,
        admin_platform,
        admin_system,
        admission,
        agent_identity,
        analytics,
        attestation,
        authz,
        cards,
        catalog_revisions,
        copilot,
        data,
        edge,
        embedding,
        estate,
        gateway,
        governance,
        governance_checks,
        governance_decide,
        incidents,
        interaction_explorer,
        interactions,
        lifecycle,
        mcp,
        notifications,
        planes,
        product_metrics,
        quarantine,
        risk,
        sources_status,
        tool_guard,
    )

    return (
        authz.BUILDER,
        notifications.BUILDER,  # before data: HitlService takes its notifiers at construction
        embedding.BUILDER,  # PRP-135: optional; before data, whose search composition reads it
        data.BUILDER,
        planes.BUILDER,
        copilot.BUILDER,
        mcp.BUILDER,
        gateway.BUILDER,
        edge.BUILDER,
        lifecycle.BUILDER,
        admission.BUILDER,
        admin_connectors.BUILDER,
        admin_platform.BUILDER,
        admin_system.BUILDER,
        sources_status.BUILDER,
        product_metrics.BUILDER,  # PRP-134: optional; installs the copilot usage sink
        quarantine.BUILDER,  # PRP-79: optional blob quarantine reader
        catalog_revisions.BUILDER,  # PRP-76: optional revision store
        estate.BUILDER,  # PRP-117: optional coverage status store
        risk.BUILDER,  # PRP-127: optional AI system register (after data: audit, HITL, catalog)
        incidents.BUILDER,  # PRP-132: optional incidents (after data and notifications)
        attestation.BUILDER,  # PRP-130: optional; after data and catalog_revisions
        agent_identity.BUILDER,
        interactions.BUILDER,
        interaction_explorer.BUILDER,  # PRP-104: reuses the interactions store factory
        governance.BUILDER,
        tool_guard.BUILDER,  # PRP-113: after planes, copilot, mcp and governance
        governance_decide.BUILDER,  # PRP-114: after governance, admin_platform, notifications
        governance_checks.BUILDER,  # PRP-129: optional; reads the risk and governance planes
        cards.BUILDER,  # PRP-131: optional; after data, risk and governance (reads their planes)
        admin.BUILDER,
        analytics.BUILDER,
    )
