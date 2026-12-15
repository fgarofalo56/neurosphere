"""In-memory world for the connector runner tests (synthetic data, fake clock, no I/O)."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from neurosphere_connector import (
    BindingEnvironment,
    ConnectorDescriptor,
    EstateConnector,
    RunContext,
    RunResult,
    not_built_descriptor,
)
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.admin.estate import (
    InMemoryConnectorLeaseStore,
    InMemoryConnectorStatusRepository,
    InMemoryUsageReportRepository,
)
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.scope import IdentityScope
from neurosphere_workers.connector_runner import (
    BindingDiscovery,
    ConnectorRunner,
    DescriptorDiscovery,
    RunnerPorts,
    RunnerSettings,
)
from pydantic import SecretStr

CUSTOMER = "acme"
DOMAIN = f"commercial:{CUSTOMER}:neurosphere:domain:d1"
OTHER_DOMAIN = f"commercial:{CUSTOMER}:neurosphere:domain:d2"
T0 = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
FAKE_TOKEN = "tok_FAKE0000000000000000"  # noqa: S105 - obviously fake
USERINFO_URL = "https://svc:hunter2fake@api.example.test/v1"
_CATALOG_EXAMPLES = (
    Path(__file__).resolve().parents[4]
    / "packages"
    / "contracts"
    / "schemas"
    / "catalog"
    / "v1"
    / "examples"
    / "valid"
)


class FakeClock:
    def __init__(self, start: datetime = T0) -> None:
        self.current = start

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += timedelta(seconds=seconds)


class GatedSleep:
    """A sleep that waits until the test calls ``fire``; no real time passes."""

    def __init__(self) -> None:
        self._waiters: list[asyncio.Future[None]] = []

    async def __call__(self, seconds: float) -> None:
        waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._waiters.append(waiter)
        await waiter

    async def fire(self) -> None:
        waiters, self._waiters = self._waiters, []
        for waiter in waiters:
            if not waiter.done():
                waiter.set_result(None)
        for _ in range(5):
            await asyncio.sleep(0)


def make_scope(domains: Sequence[str]) -> IdentityScope:
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": f"commercial:{CUSTOMER}:entra:person:p-{'a' * 64}",
            "principal_pseudonym": f"p-{'a' * 64}",
            "principal_kind": "user",
        },
        "roles": [{"role": "domain_steward", "domain_ids": list(domains)}],
        "allowed_domains": list(domains),
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(b"a").hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


class StaticScopes:
    def __init__(self, scope: IdentityScope) -> None:
        self.scope = scope

    async def get(self) -> IdentityScope:
        return self.scope


class FakeReader:
    """Stands in for the Key Vault reader: values keyed by secret URI."""

    def __init__(self, values: dict[str, str] | None = None) -> None:
        self.values = values or {}

    async def read(self, reference: Any) -> SecretStr:
        try:
            return SecretStr(self.values[reference.secret_uri])
        except KeyError:
            raise RuntimeError(f"no secret {FAKE_TOKEN} at {USERINFO_URL}") from None


def make_config(
    kind: str = "m365_copilot",
    connector_id: str = "cfg-a",
    *,
    settings: dict[str, Any] | None = None,
    domain_ids: Sequence[str] = (DOMAIN,),
    enabled: bool = True,
) -> ConnectorConfig:
    return ConnectorConfig.model_validate(
        {
            "schema_version": "1.0.0",
            "connector_id": connector_id,
            "connector_kind": kind,
            "domain_ids": list(domain_ids),
            "settings": settings or {},
            "credential": None,
            "enabled": enabled,
        }
    )


Collect = Callable[[RunContext], Awaitable[RunResult]]


class ScriptedConnector(EstateConnector):
    def __init__(self, manifest: Any, collect: Collect) -> None:
        super().__init__()
        self._manifest = manifest
        self._collect = collect

    @property
    def manifest(self) -> Any:
        return self._manifest

    async def collect(self, ctx: RunContext) -> RunResult:
        return await self._collect(ctx)


def make_descriptor(
    kind: str = "m365_copilot",
    collect: Collect | None = None,
    *,
    status: str = "built",
    mode: str = "read",
    allowed_hosts: tuple[str, ...] = ("api.example.test",),
    emits_events: bool = False,
    clouds: tuple[str, ...] = ("commercial",),
    min_interval: int = 60,
    default_interval: int = 300,
) -> ConnectorDescriptor:
    scaffold = not_built_descriptor(
        kind=kind, display_name=f"Demo {kind}", package_dir="demo-kind", owner_prp="PRP-1"
    )
    manifest = scaffold.conformance_factory().manifest  # type: ignore[union-attr]

    async def default(_ctx: RunContext) -> RunResult:
        return RunResult()

    def build(_ctx: RunContext) -> EstateConnector:
        return ScriptedConnector(manifest, collect or default)

    return ConnectorDescriptor(
        kind=kind,
        display_name=f"Demo {kind}",
        mode=mode,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        not_built_reason="Not built yet: scheduled in PRP-1." if status == "not_built" else None,
        verification_file="docs/connectors/verification/demo-kind.md",
        supported_clouds=clouds,  # type: ignore[arg-type]
        allowed_hosts=allowed_hosts,
        settings={},
        default_interval_seconds=default_interval,
        min_interval_seconds=min_interval,
        emits_events=emits_events,
        credential_kinds=(),
        build=build,
        conformance_factory=lambda: build(None),  # type: ignore[arg-type]
    )


def agent_doc(name: str = "support-bot", domain: str = DOMAIN, **over: Any) -> dict[str, Any]:
    raw = json.loads((_CATALOG_EXAMPLES / "agent.minimal-and-typical.json").read_text("utf-8"))
    raw.update(
        id=f"commercial:{CUSTOMER}:foundry:agent:{name}",
        customer_id=CUSTOMER,
        domain_id=domain,
        version=1,
        etag="caller-etag",
        current_version_id=None,
    )
    raw.update(over)
    return raw


def grounding_doc(name: str = "idx-1", domain: str = DOMAIN, **over: Any) -> dict[str, Any]:
    path = _CATALOG_EXAMPLES / "grounding_source.external-labels.json"
    raw = json.loads(path.read_text("utf-8"))
    raw.update(
        id=f"commercial:{CUSTOMER}:foundry:grounding_source:{name}",
        customer_id=CUSTOMER,
        domain_id=domain,
        version=1,
        etag="caller-etag",
    )
    raw.update(over)
    return raw


def label(label_id: str = "pii", observed_at: str = "2026-12-02T08:00:00Z") -> dict[str, Any]:
    return {
        "system": "purview",
        "label_kind": "tag",
        "label_id": label_id,
        "label_name": label_id,
        "source_asset_ref": None,
        "observed_at": observed_at,
    }


def edge_doc(name: str = "e-1", domain: str = DOMAIN, **over: Any) -> dict[str, Any]:
    raw = json.loads((_CATALOG_EXAMPLES / "depends_on.asserted.json").read_text("utf-8"))
    raw.update(
        id=f"commercial:{CUSTOMER}:neurosphere:depends_on:{name}",
        source_id=f"commercial:{CUSTOMER}:foundry:service:src",
        target_id=f"commercial:{CUSTOMER}:foundry:service:dst",
        customer_id=CUSTOMER,
        domain_id=domain,
        version=1,
        etag="caller-etag",
        provenance={
            "method": "import",
            "source_id": "cfg-a",
            "recorded_at": "2026-12-01T08:00:00Z",
        },
    )
    raw.update(over)
    return raw


@dataclass
class World:
    clock: FakeClock = field(default_factory=FakeClock)
    leases: InMemoryConnectorLeaseStore = field(default_factory=InMemoryConnectorLeaseStore)
    catalog: InMemoryCatalogRepository = field(default_factory=InMemoryCatalogRepository)
    audit_store: InMemoryAuditStore = field(default_factory=InMemoryAuditStore)
    reader: FakeReader = field(default_factory=FakeReader)
    scopes: StaticScopes = field(
        default_factory=lambda: StaticScopes(make_scope([DOMAIN, OTHER_DOMAIN]))
    )
    http: Callable[[httpx.Request], httpx.Response] | None = None

    def __post_init__(self) -> None:
        self.audit = AuditRepository(self.audit_store)
        self.statuses = InMemoryConnectorStatusRepository(self.leases)
        self.usage = InMemoryUsageReportRepository(self.leases)
        self.catalog = InMemoryCatalogRepository(clock=self.clock)

    def ports(self) -> RunnerPorts:
        def factory(descriptor: ConnectorDescriptor) -> httpx.AsyncClient:
            handler = self.http or (lambda request: httpx.Response(200))
            return httpx.AsyncClient(transport=httpx.MockTransport(handler))

        return RunnerPorts(
            customer_id=CUSTOMER,
            cloud="commercial",
            catalog=self.catalog,
            scopes=self.scopes,
            audit=self.audit,
            usage=self.usage,
            secret_reader=lambda _config: self.reader,
            http_factory=factory,
        )

    def runner(
        self,
        descriptors: Sequence[ConnectorDescriptor],
        configs: Sequence[ConnectorConfig],
        *,
        worker_id: str = "runner-a",
        sleep: Callable[[float], Awaitable[object]] | None = None,
        bindings: BindingDiscovery | None = None,
        settings: RunnerSettings | None = None,
        refused: dict[str, str] | None = None,
        source: Callable[[], Awaitable[Sequence[ConnectorConfig]]] | None = None,
    ) -> ConnectorRunner:
        async def listed() -> Sequence[ConnectorConfig]:
            return list(configs)

        return ConnectorRunner(
            ports=self.ports(),
            leases=self.leases,
            statuses=self.statuses,
            descriptors=DescriptorDiscovery(
                found={d.kind: d for d in descriptors}, refused=refused or {}
            ),
            bindings=bindings or BindingDiscovery(found={}),
            configs=source or listed,
            settings=settings or RunnerSettings(jitter_percent=0),
            worker_id=worker_id,
            clock=self.clock,
            sleep=sleep or GatedSleep(),
            rng=lambda: 0.0,
        )


def audit_text(world: World) -> str:
    """Every stored audit document, as one string (for leak greps)."""
    return "\n".join(world.audit_store._docs.values())  # type: ignore[attr-defined]


async def run_once(runner: ConnectorRunner) -> None:
    await runner.tick()
    await runner.drain()


def env_of(_: BindingEnvironment) -> None:  # pragma: no cover - typing aid
    return None
