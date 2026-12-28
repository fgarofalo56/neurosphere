"""``RunContext`` assembly for one run of one config (PRP-117).

Everything a connector may use is built here and nothing else is reachable from it: the guarded
HTTP client, the credential broker over the existing Key Vault reader, the pseudonymizer (salt from
the ``pseudonym_salt_uri`` setting), the tenancy-checked sinks and, when the kind has a binding,
that binding's targets, ports and extras. A binding that raises is recorded as
``binding_unavailable`` and the kind runs with the default create-only sink.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

import httpx
from neurosphere_connector import (
    BindingEnvironment,
    ConnectorBinding,
    ConnectorDescriptor,
    CredentialBroker,
    InventoryPorts,
    RunContext,
)
from neurosphere_connector.binding import (
    EXTRA_TARGETS,
    EXTRA_UPDATE_FIELDS,
    EXTRA_UPSERT_EDGES,
    RESERVED_EXTRA_KEYS,
)
from neurosphere_connector.vault import SecretValue
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_contracts.connectors.v1.connector_manifest import CredentialRef
from neurosphere_core.admin.estate import UsageReportRepository
from neurosphere_core.audit import AuditRepository
from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.cloud import CloudName
from neurosphere_core.errors import CapabilityUnavailableError

from neurosphere_workers.connector_config.keyvault import SecretReader
from neurosphere_workers.connector_runner.audit import EstateAuditor, ScopeSource
from neurosphere_workers.connector_runner.catalog_view import ScopedCatalogView
from neurosphere_workers.connector_runner.discovery import BindingDiscovery
from neurosphere_workers.connector_runner.egress import build_http_client
from neurosphere_workers.connector_runner.lease import LeaseHandle
from neurosphere_workers.connector_runner.pseudonym import (
    HmacPseudonymizer,
    UnavailablePseudonymizer,
    salt_from_secret,
)
from neurosphere_workers.connector_runner.reasons import BINDING_UNAVAILABLE
from neurosphere_workers.connector_runner.sink_edges import RunnerEdgeSink
from neurosphere_workers.connector_runner.sink_entity import RunnerEntityFieldSink
from neurosphere_workers.connector_runner.sink_events import EventPoster, RunnerEventSink
from neurosphere_workers.connector_runner.sink_inventory import RunnerInventorySink
from neurosphere_workers.connector_runner.sink_usage import RunnerUsageSink
from neurosphere_workers.connector_runner.tenancy import TenancyGuard
from neurosphere_workers.connector_runner.tokens import CredentialFactory, ManagedIdentityTokens

__all__ = [
    "PRODUCER_VAULT_KEY",
    "SALT_KEY",
    "BuiltRun",
    "RunContextFactory",
    "RunnerPorts",
]

SALT_KEY: Final = "pseudonym_salt_uri"
PRODUCER_VAULT_KEY: Final = "producer_vault_uri"
_PRODUCER_ID_KEY: Final = "producer_id"
_CREDENTIAL_UNAVAILABLE: Final = "connector_credential_unavailable"
_log = logging.getLogger("neurosphere.workers.connector_runner")

HttpFactory = Callable[[ConnectorDescriptor], httpx.AsyncClient]
PosterFactory = Callable[[str, str], EventPoster]


@dataclass(frozen=True)
class RunnerPorts:
    """Everything the runner needs from the platform, injected (in-memory twins in tests)."""

    customer_id: str
    cloud: str
    catalog: CatalogRepository
    scopes: ScopeSource
    audit: AuditRepository
    usage: UsageReportRepository
    #: Builds the Key Vault reader for a config (the existing ``build_reader``).
    secret_reader: Callable[[ConnectorConfig], SecretReader]
    #: ``(producer_id, secret) -> poster`` for descriptors with ``emits_events``.
    poster_factory: PosterFactory | None = None
    #: Override of the guarded HTTP client (tests); production builds ``EgressGuardedTransport``.
    http_factory: HttpFactory | None = None
    #: Override of the managed-identity credential (tests); production: ``DefaultAzureCredential``.
    credential_factory: CredentialFactory | None = None


@dataclass
class BuiltRun:
    ctx: RunContext
    http: httpx.AsyncClient
    usage_sink: RunnerUsageSink
    inventory_sink: RunnerInventorySink
    event_sink: RunnerEventSink | None
    binding_reason: str | None = None


class _KeyVaultResolver:
    def __init__(self, reader: SecretReader) -> None:
        self._reader = reader

    async def resolve(self, ref: CredentialRef) -> SecretValue:
        secret = await self._reader.read(
            CredentialReference(kind="key_vault_secret", secret_uri=ref.vault_ref)
        )
        return SecretValue(secret.get_secret_value())


class _UnavailableEvents:
    def __init__(self, reason: str) -> None:
        self._reason = reason

    async def emit(self, event: Mapping[str, object]) -> None:
        raise CapabilityUnavailableError(self._reason)


def _text(config: ConnectorConfig, key: str) -> str | None:
    raw = config.settings.get(key)
    value: Any = getattr(raw, "root", raw)
    return value if isinstance(value, str) and value else None


async def _await(value: Any) -> Any:
    return (await value) if inspect.isawaitable(value) else value


class RunContextFactory:
    def __init__(
        self,
        ports: RunnerPorts,
        bindings: BindingDiscovery,
        *,
        clock: Callable[[], datetime],
    ) -> None:
        self._ports = ports
        self._bindings = bindings
        self._clock = clock

    def binding_state(self, kind: str) -> str | None:
        """``binding_unavailable`` (or another refusal code) when a declared binding is unusable."""
        return self._bindings.unavailable.get(kind)

    async def _salt(self, config: ConnectorConfig, kind: str) -> Any:
        uri = _text(config, SALT_KEY)
        if uri is None:
            return UnavailablePseudonymizer()
        try:
            secret = await self._ports.secret_reader(config).read(
                CredentialReference(kind="key_vault_secret", secret_uri=uri)
            )
        except Exception:
            return UnavailablePseudonymizer()
        salt = salt_from_secret(secret.get_secret_value())
        if salt is None:
            return UnavailablePseudonymizer()
        return HmacPseudonymizer(
            salt=salt, cloud=self._ports.cloud, customer_id=self._ports.customer_id, source=kind
        )

    async def _events(
        self,
        config: ConnectorConfig,
        descriptor: ConnectorDescriptor,
        guard: TenancyGuard,
        handle: LeaseHandle,
    ) -> tuple[Any, RunnerEventSink | None]:
        if not descriptor.emits_events:
            return _UnavailableEvents("connector_events_not_declared"), None
        uri, producer = _text(config, PRODUCER_VAULT_KEY), _text(config, _PRODUCER_ID_KEY)
        factory = self._ports.poster_factory
        if uri is None or producer is None or factory is None:
            return _UnavailableEvents(_CREDENTIAL_UNAVAILABLE), None
        try:
            secret = await self._ports.secret_reader(config).read(
                CredentialReference(kind="key_vault_secret", secret_uri=uri)
            )
            poster = factory(producer, secret.get_secret_value())
        except Exception:
            return _UnavailableEvents(_CREDENTIAL_UNAVAILABLE), None
        sink = RunnerEventSink(
            poster=poster, guard=guard, handle=handle, connector_kind=descriptor.kind
        )
        return sink, sink

    def _broker(self, config: ConnectorConfig) -> CredentialBroker:
        cred = config.credential
        refs: list[CredentialRef] = []
        if cred is not None and cred.kind == "key_vault_secret" and cred.secret_uri:
            refs.append(CredentialRef(name="primary", vault_ref=cred.secret_uri))
        return CredentialBroker(_KeyVaultResolver(self._ports.secret_reader(config)), refs)

    async def build(
        self,
        config: ConnectorConfig,
        descriptor: ConnectorDescriptor,
        handle: LeaseHandle,
        *,
        since: datetime | None,
    ) -> BuiltRun:
        ports, clock = self._ports, self._clock
        config_id = config.connector_id.root
        domain_ids = [d.root for d in config.domain_ids]
        guard = TenancyGuard.of(
            customer_id=ports.customer_id,
            cloud=ports.cloud,
            connector_id=config_id,
            domain_ids=domain_ids,
        )
        auditor = EstateAuditor(ports.audit, ports.scopes, ports.customer_id)
        inventory = RunnerInventorySink(
            repository=ports.catalog,
            scopes=ports.scopes,
            guard=guard,
            handle=handle,
            auditor=auditor,
            connector_kind=descriptor.kind,
            domain_id=domain_ids[0],
            clock=clock,
        )
        sinks = InventoryPorts(
            create=inventory,
            update_fields=RunnerEntityFieldSink(
                repository=ports.catalog,
                scopes=ports.scopes,
                guard=guard,
                handle=handle,
                auditor=auditor,
                clock=clock,
            ),
            upsert_edges=RunnerEdgeSink(
                repository=ports.catalog,
                scopes=ports.scopes,
                guard=guard,
                handle=handle,
                auditor=auditor,
                clock=clock,
                connector_kind=descriptor.kind,
            ),
        )
        usage = RunnerUsageSink(
            repository=ports.usage,
            guard=guard,
            handle=handle,
            auditor=auditor,
            connector_kind=descriptor.kind,
        )
        events, event_sink = await self._events(config, descriptor, guard, handle)
        http = (
            ports.http_factory(descriptor)
            if ports.http_factory is not None
            else build_http_client(descriptor.allowed_hosts)
        )
        env = BindingEnvironment(
            catalog=ScopedCatalogView(ports.catalog, ports.scopes, guard),
            clock=clock,
            customer_id=ports.customer_id,
            config_id=config_id,
            sinks=sinks,
        )
        binding = self._bindings.found.get(descriptor.kind)
        create, extras, binding_reason = (
            inventory,
            {},
            self._bindings.unavailable.get(descriptor.kind),
        )
        if binding is not None:
            try:
                create, extras = await _apply_binding(binding, env, inventory, handle)
            except Exception:
                create, extras, binding_reason = inventory, {}, BINDING_UNAVAILABLE
                _log.warning(
                    "connector binding unavailable; using the default sink",
                    extra={
                        "event": "worker.connector_binding_unavailable",
                        "connector_kind": descriptor.kind,
                        "reason": BINDING_UNAVAILABLE,
                    },
                )
        ctx = RunContext(
            config=config,
            credentials=self._broker(config),
            http=http,
            usage=usage,
            inventory=create,
            events=events,
            pseudonymize=await self._salt(config, descriptor.kind),
            clock=clock,
            since=since,
            extras=extras,
            tokens=ManagedIdentityTokens(
                config=config,
                descriptor=descriptor,
                cloud=CloudName(ports.cloud),
                clock=clock,
                credential_factory=ports.credential_factory,
            ),
        )
        return BuiltRun(ctx, http, usage, inventory, event_sink, binding_reason)


class _FencedCreate:
    """A binding's own create port, held to the runner's lease like the default sink."""

    def __init__(self, inner: Any, handle: LeaseHandle) -> None:
        self._inner = inner
        self._handle = handle

    async def create(
        self, *, entity_kind: str, natural_key: str, attributes: Mapping[str, Any]
    ) -> bool:
        self._handle.ensure()
        return await self._inner.create(
            entity_kind=entity_kind, natural_key=natural_key, attributes=attributes
        )


async def _apply_binding(
    binding: ConnectorBinding,
    env: BindingEnvironment,
    default: RunnerInventorySink,
    handle: LeaseHandle,
) -> tuple[Any, dict[str, object]]:
    extras: dict[str, object] = {}
    create: Any = default
    if binding.targets is not None:
        extras[EXTRA_TARGETS] = tuple(await _await(binding.targets(env)))
    if binding.inventory is not None:
        ports = await _await(binding.inventory(env))
        if not isinstance(ports, InventoryPorts):
            raise TypeError("binding inventory hook returned the wrong type")
        if ports.create is not default:
            if not callable(getattr(ports.create, "create", None)):
                raise TypeError("binding inventory hook returned no create port")
            create = _FencedCreate(ports.create, handle)
        if ports.update_fields is not None:
            extras[EXTRA_UPDATE_FIELDS] = ports.update_fields
        if ports.upsert_edges is not None:
            extras[EXTRA_UPSERT_EDGES] = ports.upsert_edges
    if binding.extras is not None:
        more = dict(await _await(binding.extras(env)))
        if RESERVED_EXTRA_KEYS & more.keys():
            raise ValueError("binding extras use a reserved key")
        extras.update(more)
    return create, extras
