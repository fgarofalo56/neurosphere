"""Worker composition recorder (PRP-88 item 1).

Builds a worker role with the real ``factories.BUILDERS`` code over fake Cosmos, Blob and Event
Hubs clients and describes what it constructed as plain JSON:

* ``reaches``: the sorted class identities of every named object reachable from the built role
  (stores, sinks, consumers, wrappers), walked through attributes, collections, closures and
  ``functools.partial`` objects (tick roles hold their stores in closures);
* ``factory_calls``: how often each client factory ran;
* bindings: ``"<holder identity> -> <kind>:<name>"`` for every object that directly holds a fake
  Cosmos container, Blob container or Event Hubs consumer, plus the sorted container names the
  fakes were asked for. A class-only snapshot passes when a store is bound to the wrong
  container; the binding record does not.

Class identity is ``"<top-level package>:<__qualname__>"`` (for example
``neurosphere_core:CosmosAggregateStore``),
never the module path, so a later item may move a class between sibling modules without changing
the golden. Fakes carry an explicit ``IDENTITY`` tag. No addresses, ids or timestamps are recorded.

Capture works by replacing, in every loaded module namespace that holds it, each Azure client
factory/constructor (``create_cosmos_client``, ``create_eventhub_consumer``,
``create_checkpoint_store``, the blob ``ContainerClient`` and the synchronous Cosmos client) with
a recording fake, wherever it was imported and wherever a later item moves the call site. Nothing
reaches a network (a guard fails any non-loopback connect).
"""

from __future__ import annotations

import functools
import os
import socket
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from types import BuiltinFunctionType, FunctionType, MethodType
from typing import Any, ClassVar

import pytest
from azure.cosmos import CosmosClient as SyncCosmosClient
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from azure.storage.blob.aio import ContainerClient
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.clients import factories as client_factories
from neurosphere_core.objectstore import ObjectStore
from neurosphere_workers.runtime import backends_azure, factories
from neurosphere_workers.runtime.factories import BUILDERS, RuntimeConfig
from neurosphere_workers.runtime.settings import AuthSettings, StoreSettings, WorkerSettings

REGEN_ENV = "NS_UPDATE_GOLDENS"
#: Read at import: the recorder clears every ``NS_*`` variable per test.
REGENERATE = os.environ.get(REGEN_ENV) == "1"
_NAMED_ROOTS = ("neurosphere",)
_MAX_DEPTH = 10
_MAX_NODES = 50000
#: Marker recorded for a role that cannot be built offline (none today; see the test module).
UNBUILDABLE = "unbuildable"

# Import every module that holds a factory before any is replaced (a module imported while the
# replacements are active would keep one for good).
_ = factories
_ = backends_azure  # the worker Azure provider holds the client factories (PRP-88 item 6a)

_CLEARED_PREFIXES = ("NS_", "AZURE_", "IDENTITY_", "MSI_", "IMDS_")


# ---------------------------------------------------------------------------------------------
# fakes
# ---------------------------------------------------------------------------------------------


class _AsyncNothing:
    """An async iterator over no rows (``query_items`` on the fake container)."""

    def __aiter__(self) -> _AsyncNothing:
        return self

    async def __anext__(self) -> Any:
        raise StopAsyncIteration


@dataclass
class FakeCosmosContainer:
    IDENTITY = "fake:CosmosContainer"
    name: str
    database: FakeCosmosDatabase

    async def read(self) -> dict[str, Any]:
        return {"id": self.name}

    async def read_item(self, *_args: Any, **_kwargs: Any) -> Any:
        raise CosmosResourceNotFoundError(message="not found")

    def query_items(self, *_args: Any, **_kwargs: Any) -> _AsyncNothing:
        return _AsyncNothing()


@dataclass
class FakeCosmosDatabase:
    IDENTITY = "fake:CosmosDatabase"
    id: str
    requested: list[str] = field(default_factory=list)

    async def create_container_if_not_exists(self, id: str, *_a: Any, **_kw: Any) -> Any:
        return self

    def get_container_client(self, name: str) -> FakeCosmosContainer:
        self.requested.append(name)
        return FakeCosmosContainer(name, self)


class FakeCosmosClient:
    IDENTITY = "fake:CosmosClient"

    def __init__(self) -> None:
        self.databases: dict[str, FakeCosmosDatabase] = {}

    async def create_database_if_not_exists(self, id: str, **_kw: Any) -> FakeCosmosDatabase:
        return self.databases.setdefault(id, FakeCosmosDatabase(id))

    def get_database_client(self, name: str) -> FakeCosmosDatabase:
        return self.databases.setdefault(name, FakeCosmosDatabase(name))

    async def close(self) -> None:
        return None


class FakeBlobContainer:
    """Stand-in for the blob ``ContainerClient`` (and the checkpoint store's container)."""

    IDENTITY = "fake:BlobContainer"
    requested: ClassVar[list[str]] = []  # reset per recording

    def __init__(self, *args: Any, **_kwargs: Any) -> None:
        self.container_name = str(args[1]) if len(args) > 1 else "?"
        self.requested.append(self.container_name)

    @classmethod
    def from_connection_string(
        cls, _conn: str, container_name: str, **_kw: Any
    ) -> FakeBlobContainer:
        return cls("conn", container_name)

    async def exists(self) -> bool:
        return True

    async def create_container(self, **_kw: Any) -> None:
        return None

    async def close(self) -> None:
        return None

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)

        async def nothing(*_a: Any, **_kw: Any) -> None:
            return None

        return nothing


class FakeEventHubConsumer:
    IDENTITY = "fake:EventHubConsumerClient"

    def __init__(self, eventhub_name: str, consumer_group: str, checkpoint_store: object) -> None:
        self.eventhub_name = eventhub_name
        self.consumer_group = consumer_group
        self.checkpoint_store = checkpoint_store

    async def close(self) -> None:
        return None


class FakeCheckpointStore:
    IDENTITY = "fake:BlobCheckpointStore"

    def __init__(self, container: str) -> None:
        self.container = container

    async def close(self) -> None:
        return None


class FakeSyncDatabase:
    IDENTITY = "fake:SyncCosmosDatabase"

    def __init__(self, owner: FakeSyncCosmos, name: str) -> None:
        self.owner = owner
        self.name = name

    def get_container_client(self, name: str) -> FakeSyncContainer:
        self.owner.requested.append(name)
        return FakeSyncContainer(name)


@dataclass
class FakeSyncContainer:
    IDENTITY = "fake:SyncCosmosContainer"
    name: str

    def query_items(self, *_args: Any, **_kwargs: Any) -> list[Any]:
        return []

    def read_item(self, *_args: Any, **_kwargs: Any) -> Any:
        raise CosmosResourceNotFoundError(message="not found")


class FakeSyncCosmos:
    """The synchronous Cosmos client the price store builds; the real one connects at init."""

    IDENTITY = "fake:SyncCosmosClient"
    requested: ClassVar[list[str]] = []  # reset per recording

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.closed = False

    def get_database_client(self, name: str) -> FakeSyncDatabase:
        return FakeSyncDatabase(self, name)

    def close(self) -> None:
        self.closed = True


# ---------------------------------------------------------------------------------------------
# class identity and the object walk
# ---------------------------------------------------------------------------------------------

_SCALARS: tuple[tuple[type, str], ...] = (
    (bool, "bool"),
    (int, "int"),
    (float, "float"),
    (str, "str"),
    (bytes, "bytes"),
    (Enum, "enum"),
)


def _is_named(cls: type) -> bool:
    return hasattr(cls, "IDENTITY") or cls.__module__.split(".")[0].startswith(_NAMED_ROOTS)


def class_identity(value: object) -> str:
    """``"<top-level package>:<qualname>"`` for a user-class instance, else a type tag."""
    if value is None:
        return "none"
    for scalar, tag in _SCALARS:
        if isinstance(value, scalar):
            return tag
    if isinstance(value, Mapping):
        return "mapping"
    if isinstance(value, list | tuple | set | frozenset):
        return "sequence"
    cls = type(value)
    tagged = getattr(cls, "IDENTITY", None)
    if isinstance(tagged, str):
        return tagged
    if isinstance(value, FunctionType | BuiltinFunctionType | MethodType | functools.partial):
        return "function"
    if callable(value) and not _is_named(cls):
        return "function"
    return f"{cls.__module__.split('.')[0]}:{cls.__qualname__}"


def _children(value: object) -> Iterator[object]:
    if isinstance(value, Mapping):
        yield from list(value.values())
        return
    if isinstance(value, list | tuple | set | frozenset):
        yield from list(value)
        return
    if isinstance(value, MethodType):
        yield value.__self__
        return
    if isinstance(value, functools.partial):
        yield value.func
        yield from value.args
        yield from value.keywords.values()
        return
    if isinstance(value, FunctionType):
        for cell in value.__closure__ or ():
            try:
                yield cell.cell_contents
            except ValueError:
                continue
        yield from value.__defaults__ or ()
        yield from (value.__kwdefaults__ or {}).values()
        return
    cls = type(value)
    if not _is_named(cls):
        return
    seen: set[str] = set()
    for klass in cls.__mro__:
        for slot in getattr(klass, "__slots__", ()):
            if isinstance(slot, str) and slot not in seen:
                seen.add(slot)
                try:
                    yield object.__getattribute__(value, slot)
                except AttributeError:
                    continue
    attrs = getattr(value, "__dict__", None)
    if isinstance(attrs, dict):
        yield from list(attrs.values())


def _is_credential(value: object) -> bool:
    for klass in type(value).__mro__:
        module = klass.__module__
        if klass.__name__.endswith(("Credential", "TokenProvider")) or module.startswith(
            ("azure.identity", "azure.core.credentials")
        ):
            return True
    return False


def walk(root: object) -> Iterator[tuple[object, list[object]]]:
    """Breadth-first ``(node, children)`` over the graph; credentials are opaque leaves."""
    visited: set[int] = {id(root)}
    level: list[object] = [root]
    for depth in range(_MAX_DEPTH + 1):
        following: list[object] = []
        for node in level:
            if isinstance(node, type | BuiltinFunctionType) or _is_credential(node):
                yield node, []
                continue
            kids = list(_children(node)) if depth < _MAX_DEPTH else []
            yield node, kids
            for child in kids:
                if id(child) not in visited:
                    visited.add(id(child))
                    following.append(child)
        if len(visited) > _MAX_NODES:
            raise AssertionError("object graph too large to record deterministically")
        level = following


CREDENTIAL_MARKER = "<credential>"


def reachable_identities(root: object) -> list[str]:
    found: set[str] = set()
    for node, _ in walk(root):
        if _is_credential(node):
            found.add(CREDENTIAL_MARKER)
        elif _is_named(type(node)) and not isinstance(node, Enum | type):
            found.add(class_identity(node))
    return sorted(found)


def _is_object_store_adapter(node: object) -> bool:
    """True for a project class satisfying the neutral ``ObjectStore`` port (S3/GCS included).

    The ``_is_named`` guard matters: the runtime Protocol check is structural, and the fake blob
    container answers every attribute through ``__getattr__``.
    """
    return not isinstance(node, type) and _is_named(type(node)) and isinstance(node, ObjectStore)


def _through_adapters(kids: list[object]) -> Iterator[object]:
    """Children with object-store adapters replaced by what they wrap (recursively)."""
    for child in kids:
        if _is_object_store_adapter(child):
            yield from _through_adapters(list(_children(child)))
        else:
            yield child


def bindings(root: object) -> list[str]:
    """``"<holder> -> <kind>:<name>"`` for each node directly holding a fake client resource.

    Object-store adapters are transparent here: a container reached through one is attributed to
    the nearest non-adapter holder (the sink, reader or backend), so the golden keeps recording
    which consumer binds which container. The composition golden still records the adapter class.
    """
    found: set[str] = set()
    for node, kids in walk(root):
        if isinstance(node, type) or _is_credential(node) or _is_object_store_adapter(node):
            continue
        holder = class_identity(node)
        for child in _through_adapters(kids):
            if isinstance(child, FakeCosmosContainer):
                found.add(f"{holder} -> cosmos:{child.name}")
            elif isinstance(child, FakeSyncContainer):
                found.add(f"{holder} -> sync-cosmos:{child.name}")
            elif isinstance(child, FakeBlobContainer):
                found.add(f"{holder} -> blob:{child.container_name}")
            elif isinstance(child, FakeCheckpointStore):
                found.add(f"{holder} -> checkpoint:{child.container}")
            elif isinstance(child, FakeEventHubConsumer):
                found.add(f"{holder} -> eventhub:{child.eventhub_name}/{child.consumer_group}")
    return sorted(found)


# ---------------------------------------------------------------------------------------------
# factory replacement
# ---------------------------------------------------------------------------------------------


class Calls:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.cosmos = FakeCosmosClient()

    def hit(self, name: str) -> None:
        self.counts[name] = self.counts.get(name, 0) + 1

    def snapshot(self) -> dict[str, int]:
        names = (
            "create_cosmos_client",
            "create_eventhub_consumer",
            "create_checkpoint_store",
            "blob.ContainerClient",
            "cosmos.CosmosClient.sync",
        )
        return {name: self.counts.get(name, 0) for name in sorted(names)}


def _replace_everywhere(original: object, replacement: object) -> list[tuple[dict[str, Any], str]]:
    swapped: list[tuple[dict[str, Any], str]] = []
    for module in list(sys.modules.values()):
        namespace = getattr(module, "__dict__", None)
        if not isinstance(namespace, dict):
            continue
        for key, value in list(namespace.items()):
            if value is original:
                namespace[key] = replacement
                swapped.append((namespace, key))
    return swapped


@contextmanager
def patched_factories(calls: Calls) -> Iterator[None]:
    """Replace every client factory wherever it is bound; restore on exit."""

    def create_cosmos_client(*_a: Any, lifetime: ClientLifetime | None = None, **_kw: Any) -> Any:
        calls.hit("create_cosmos_client")
        return calls.cosmos

    def create_eventhub_consumer(
        _settings: Any,
        *,
        eventhub_name: str,
        consumer_group: str,
        checkpoint_store: object = None,
        **_kw: Any,
    ) -> Any:
        calls.hit("create_eventhub_consumer")
        return FakeEventHubConsumer(eventhub_name, consumer_group, checkpoint_store)

    def create_checkpoint_store(_settings: Any, *, container: str, **_kw: Any) -> Any:
        calls.hit("create_checkpoint_store")
        return FakeCheckpointStore(container)

    class CountedBlob(FakeBlobContainer):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            calls.hit("blob.ContainerClient")
            super().__init__(*args, **kwargs)

    class CountedSync(FakeSyncCosmos):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            calls.hit("cosmos.CosmosClient.sync")
            super().__init__(*args, **kwargs)

    # Counted classes keep the fake's identity tag; ``IDENTITY`` is inherited.
    plan: list[tuple[object, object]] = [
        (client_factories.create_cosmos_client, create_cosmos_client),
        (client_factories.create_eventhub_consumer, create_eventhub_consumer),
        (client_factories.create_checkpoint_store, create_checkpoint_store),
        (ContainerClient, CountedBlob),
        (SyncCosmosClient, CountedSync),
    ]
    restore: list[tuple[dict[str, Any], str, object]] = []
    try:
        for original, replacement in plan:
            for namespace, key in _replace_everywhere(original, replacement):
                restore.append((namespace, key, original))
        yield
    finally:
        for namespace, key, original in reversed(restore):
            namespace[key] = original


@contextmanager
def _no_outbound_network() -> Iterator[None]:
    original = socket.socket.connect

    def guarded(self: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError("the worker composition snapshot must not open a connection")
        return original(self, address)

    socket.socket.connect = guarded  # type: ignore[method-assign]
    try:
        yield
    finally:
        socket.socket.connect = original  # type: ignore[method-assign]


# ---------------------------------------------------------------------------------------------
# env and the recorder fixture
# ---------------------------------------------------------------------------------------------


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _local_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in sorted(os.environ):
        if name.startswith(_CLEARED_PREFIXES):
            monkeypatch.delenv(name, raising=False)
    root = _repo_root()
    if str(root) not in sys.path:
        sys.path.append(str(root))
    from sandbox.evaluation.build import DATA_DIR

    monkeypatch.setenv("NS_ENV", "local")
    monkeypatch.setenv("NS_CLOUD", "commercial")
    # Placeholders only: the clients are fakes, nothing authenticates with these.
    monkeypatch.setenv("NS_COSMOS_KEY", "local-" + "placeholder")
    monkeypatch.setenv("NS_BLOB_CONNECTION_STRING", "UseDevelopmentStorage" + "=true")
    monkeypatch.setenv("NS_EVENTHUBS_CONNECTION_STRING", "Endpoint=sb://local/;placeholder=1")
    monkeypatch.setenv("NS_WORKER_REC_DATA_DIR", str(DATA_DIR))
    monkeypatch.setenv("NS_WORKER_EVAL_DATA_DIR", str(DATA_DIR))
    monkeypatch.setenv("NS_WORKER_EVAL_JUDGE", "fixture")
    monkeypatch.setenv("NS_WORKER_TENANT_ID", "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0")
    monkeypatch.setenv("NS_WORKER_OBJECT_ID", "6c1d2e3f-4a5b-4c6d-8e7f-90a1b2c3d4e5")


def _config() -> RuntimeConfig:
    from neurosphere_core.cloud import Settings

    return RuntimeConfig(Settings(env="local"), WorkerSettings(), StoreSettings(), AuthSettings())


Recorder = Callable[..., Any]

_DOMAIN = "commercial:synthco:snapshot:domain:d1"
#: Placeholders only: nothing authenticates with these (the clients are fakes, no network).
_PRODUCER = "snapshot-" + "producer"
_GUID_A = "11111111-2222-4333-8444-555555555555"
_GUID_B = "66666666-7777-4888-9999-000000000000"

#: Minimal environment that takes a connector role off its idle path, keyed by role. A role listed
#: here is recorded a second time as ``<role>[configured]`` (see ``variant_key``).
CONFIGURED_ENV: dict[str, dict[str, str]] = {
    "gateway_poll": {
        "NS_GATEWAY_POLL_DOMAIN_IDS": _DOMAIN,
        "NS_GATEWAY_POLL_PRODUCER_SECRET": _PRODUCER,
        "NS_API_BASE_URL": "http://127.0.0.1:8000",
    },
    "foundry_discovery": {
        "NS_FOUNDRY_DISCOVERY_PROJECTS": "snapshot-resource/snapshot-project",
        "NS_FOUNDRY_DISCOVERY_DOMAIN_ID": _DOMAIN,
    },
    "billing_export": {
        "NS_BILLING_EXPORT_STORAGE_ACCOUNT_URL": "https://snapshotacct.blob.core.windows.net",
        "NS_BILLING_EXPORT_CONTAINER": "snapshot-exports",
        "NS_BILLING_EXPORT_MANIFEST_BLOB": "snapshot/manifest.json",
        "NS_BILLING_EXPORT_DOMAIN_ID": _DOMAIN,
        "NS_BILLING_EXPORT_PRODUCER_SECRET": _PRODUCER,
        "NS_API_BASE_URL": "http://127.0.0.1:8000",
    },
    "azure_monitor_ai": {
        "NS_AZURE_MONITOR_AI_WORKSPACE_IDS": f"{_GUID_A},{_GUID_B}",
        "NS_AZURE_MONITOR_AI_DOMAIN_ID": _DOMAIN,
        "NS_AZURE_MONITOR_AI_PRODUCER_SECRET": _PRODUCER,
        "NS_API_BASE_URL": "http://127.0.0.1:8000",
    },
    # a write target that reads the gateway registry and the deploy ownership register
    "actions": {
        "NS_APIM_ENABLED": "true",
        "NS_APIM_GATEWAY_ID": "gw-" + "0123456789abcdef" * 2,
        "NS_APIM_DOMAIN_ID": _DOMAIN,
        "NS_DEPLOY_APPLY_ENABLED": "true",
        "NS_DEPLOY_APPLY_REGISTER_CONTAINER": "snapshot-deploy-register",
    },
    # the interaction_content target (Cosmos index plus blob content)
    "lifecycle": {"NS_INTERACTION_CONTENT_CONTAINER": "snapshot-interactions"},
    # the offline pilot stage (policy stack, identity and a HITL service on top of the online one)
    "evaluation": {
        "NS_WORKER_EVAL_PILOT_DATASET_IDS": "sbx-groundedness-pilot",
        "NS_WORKER_EVAL_PILOT_DOMAIN_ID": _DOMAIN,
        "NS_WORKER_EVAL_PILOT_SUBJECT_ID": "commercial:synthco:snapshot:agent:a1",
    },
    # every rule: content filter, shadow AI (subscriptions) and the gateway fragment check
    "detections": {
        "NS_WORKER_DETECT_ENABLED": "true",
        "NS_WORKER_DETECT_DOMAIN_ID": _DOMAIN,
        "NS_WORKER_DETECT_FOUNDRY_ACCOUNTS": f"{_GUID_A}/snapshot-rg/snapshot-acct/eastus",
        "NS_WORKER_DETECT_ACCEPTABLE_RAI_POLICIES": "Microsoft.Default",
        "NS_WORKER_DETECT_REQUIRED_APIM_FRAGMENTS": "snapshot-fragment",
        "NS_WORKER_DETECT_SUBSCRIPTIONS": _GUID_B,
    },
}


def variant_key(role: str, configured: bool) -> str:
    return f"{role}[configured]" if configured else role


@pytest.fixture
def record_role(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    """``await record_role(name, configured=False)`` -> ``{"composition", "bindings"}``."""
    _local_env(monkeypatch)

    async def record(role: str, configured: bool = False) -> dict[str, Any]:
        FakeBlobContainer.requested = []
        FakeSyncCosmos.requested = []
        calls = Calls()
        extra = CONFIGURED_ENV[role] if configured else {}
        with monkeypatch.context() as scoped:
            for name, value in extra.items():
                scoped.setenv(name, value)
            return await _record(role, calls)

    async def _record(role: str, calls: Calls) -> dict[str, Any]:
        async with ClientLifetime() as lifetime:
            with patched_factories(calls), _no_outbound_network():
                try:
                    built = await BUILDERS[role](_config(), lifetime)
                except Exception as exc:
                    reason = getattr(exc, "reason", type(exc).__name__)
                    marker = {"class": UNBUILDABLE, "reason": str(reason)}
                    return {"composition": marker, "bindings": {"unbuildable": str(reason)}}
            cosmos_requested = sorted(
                name for db in calls.cosmos.databases.values() for name in db.requested
            )
            composition = {
                "class": class_identity(built),
                "reaches": [n for n in reachable_identities(built) if n != class_identity(built)],
                "factory_calls": calls.snapshot(),
            }
            container_bindings = {
                "bound": bindings(built),
                "cosmos_requested": cosmos_requested,
                "blob_requested": sorted(FakeBlobContainer.requested),
            }
            return {"composition": composition, "bindings": container_bindings}

    return record
