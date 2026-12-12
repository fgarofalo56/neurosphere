"""Composition snapshot recorder (PRP-87 item 2).

Composes the API the way the runtime tests do (``NS_ENV=local``, because composition overrides
are refused elsewhere) and records what the builders installed, as a plain JSON document:

* ``components``: every component and startup step with its state and reason code;
* ``readyz``: the ``/readyz`` status code and dependency map;
* ``builders``: the builders in the order they actually ran;
* ``state``: every ``app.state`` attribute, and ``shared``: every shared key a builder
  published, each mapped to the class identity of the object plus ``reaches``, the sorted set
  of class identities reachable from it (so a store buried inside a service still counts);
* ``routes``: ``"METHODS path name"`` in registration order;
* ``factory_calls``: calls to every patched client factory / credential class, per name.

Why the Cosmos stores really are constructed: the overrides carry ``cosmos_client_factory``
(a fake client) and NOT ``backends``, so each builder runs its ``Cosmos*`` construction code
over the fake. A snapshot built from prebuilt in-memory stores would prove nothing.

Class identity is ``"<top-level package>:<__qualname__>"`` (for example
``neurosphere_core:CosmosJobStore``), never the full module path. The refactor this snapshot
guards moves classes between sibling modules of the same package (``jobs`` -> ``jobs_cosmos``)
and keeps the old import path; the module path changes, the package and qualified name do not.
Values that are not instances of a user class are recorded as a stable type tag
(``none``, ``bool``, ``str``, ``function``...), never a repr: no addresses, ids or timestamps.

Factory counting survives moves too: each factory is wrapped where it is DEFINED, and then every
module attribute (in any module of ``sys.modules``) that is the same object is replaced by the
same wrapper, so a call counts no matter which module imported it or where a later item moves
the call site. Wrappers never reach a network: the Cosmos and Event Hubs factories return fakes,
and the unused consumer / checkpoint factories raise.
"""

from __future__ import annotations

import importlib
import os
import socket
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from types import BuiltinFunctionType, FunctionType, MethodType
from typing import Any

import pytest
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    AUDIENCE,
    TENANT,
    FakeClock,
    StandInJwksFetcher,
    dev_issuer,
)
from azure.storage.blob.aio import ContainerClient
from fastapi.routing import iter_route_contexts
from neurosphere_api.app import create_app
from neurosphere_api.deploy.apply.bootstrap import configure_apply_from_settings
from neurosphere_api.deploy.scan.bootstrap import configure_scan_from_settings
from neurosphere_api.ingest.bootstrap import configure_ingest_from_settings
from neurosphere_api.runtime import CompositionOverrides, compose_app
from neurosphere_api.runtime.builders import BuildContext, BuilderSpec, default_builders
from neurosphere_core.admin.runtime import PROCESS_CACHE
from neurosphere_core.auth.jwt import JwksCache, JwtConfig, JwtValidator, entra_jwks_uri
from neurosphere_core.cloud import CloudName, Settings
from runtime_api.runtime_helpers import (  # pyright: ignore[reportMissingImports]
    FakeCosmosClient,
    configure_auth_env,
)
from starlette.testclient import TestClient

__all__ = [
    "Profile",
    "class_identity",
    "factory_patches",
    "record_profile",
]

#: Packages whose instances are walked and named. Everything else is a type tag.
_NAMED_ROOTS = ("neurosphere", "azure", "runtime_api", "composition_snapshot")
_MAX_DEPTH = 4
_MAX_NODES = 20000
_CAPTURE = "snapshot-capture"

# Import every builder module now, before any factory is wrapped: a module imported while the
# wrappers are active would keep a wrapper for good (see ``_sweep_stale_wrappers``).
default_builders()


@dataclass(frozen=True)
class Profile:
    name: str
    cloud: str
    env: Mapping[str, str] = field(default_factory=dict)
    #: Also point the quarantine reader at the development-storage blob emulator string.
    blob: bool = False
    #: Leave ``cosmos_client_factory`` out of the overrides, so ``compose_app`` itself builds the
    #: client through ``create_cosmos_client`` (the patched factory hands back the fake) and runs
    #: the ``cosmos_containers`` startup step. The other profiles take the override path.
    cosmos_from_settings: bool = False


# ---------------------------------------------------------------------------------------------
# class identity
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
    return cls.__module__.split(".")[0].startswith(_NAMED_ROOTS)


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
    if isinstance(value, FunctionType | BuiltinFunctionType | MethodType) or (
        callable(value) and (not _is_named(type(value)))
    ):
        return "function"
    cls = type(value)
    top = cls.__module__.split(".")[0]
    return f"{top}:{cls.__qualname__}"


def _children(value: object) -> Iterator[object]:
    if isinstance(value, Mapping | list | tuple | set | frozenset):
        # One representative per class: a container of 10k fixture rows names its classes once.
        items = value.values() if isinstance(value, Mapping) else value
        picked: dict[str, object] = {}
        for item in items:
            picked.setdefault(class_identity(item), item)
        for identity in sorted(picked):
            yield picked[identity]
        return
    if isinstance(value, MethodType):
        yield value.__self__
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
        yield from attrs.values()


#: Recorded in ``reaches`` for any credential or token provider, whatever its concrete class.
CREDENTIAL_MARKER = "<credential>"
_CREDENTIAL_MODULES = ("azure.identity", "azure.core.credentials")
_REGISTRY_NAMES = frozenset({"Backends", "BackendRegistry", "BackendContext"})
_REGISTRY_MODULE = "neurosphere_core.platform.registry"


def _boundary(value: object) -> str | None:
    """``"credential"``, ``"registry"`` or ``None``: objects the walk treats as opaque leaves.

    Credentials, token providers and backend registries change shape under planned refactors
    (a raw ``DefaultAzureCredential`` becomes ``AzureTokenProvider(credential)``; builders start
    to hold a ``Backends`` object) without any behaviour change, and a credential chain varies
    with the installed SDK and environment. So they are never entered, and never named.
    """
    for klass in type(value).__mro__:
        module = klass.__module__
        name = klass.__name__
        if module == _REGISTRY_MODULE or name in _REGISTRY_NAMES:
            return "registry"
        if (
            name.endswith(("Credential", "TokenProvider"))
            or module in _CREDENTIAL_MODULES
            or module.startswith(tuple(f"{m}." for m in _CREDENTIAL_MODULES))
        ):
            return "credential"
    return None


def reachable_identities(root: object) -> list[str]:
    """Sorted unique identities of every named instance reachable from ``root``.

    Credentials and token providers contribute one ``CREDENTIAL_MARKER``; registries nothing.
    """
    # Breadth-first with a visited set: a node is expanded at its shallowest depth, so the result
    # does not depend on dict / set iteration order (hash seed).
    found: set[str] = set()
    visited: set[int] = {id(root)}
    level: list[object] = [root]
    for depth in range(_MAX_DEPTH + 1):
        following: list[object] = []
        for node in level:
            if isinstance(node, type | FunctionType | BuiltinFunctionType):
                continue
            boundary = _boundary(node)
            if boundary == "credential":
                found.add(CREDENTIAL_MARKER)
                continue
            if boundary == "registry":
                continue
            if _is_named(type(node)) and not isinstance(node, Enum):
                found.add(class_identity(node))
            if depth == _MAX_DEPTH:
                continue
            for child in _children(node):
                if id(child) not in visited:
                    visited.add(id(child))
                    following.append(child)
        if len(visited) > _MAX_NODES:
            raise AssertionError("object graph too large to record deterministically")
        level = following
    return sorted(found)


def _describe(value: object) -> dict[str, Any]:
    identity = class_identity(value)
    reaches = [name for name in reachable_identities(value) if name != identity]
    return {"class": identity, "reaches": reaches} if reaches else {"class": identity}


# ---------------------------------------------------------------------------------------------
# factory patching
# ---------------------------------------------------------------------------------------------


class _FakeProducer:
    """Event Hubs producer stand-in: closes cleanly, sends nowhere."""

    async def close(self) -> None:
        return None

    async def send_batch(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    async def create_batch(self, *_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the composition snapshot never sends")


class FactoryCounter:
    def __init__(self, fake_cosmos: FakeCosmosClient) -> None:
        self.counts: dict[str, int] = {}
        self.fake_cosmos = fake_cosmos

    def hit(self, name: str) -> None:
        self.counts[name] = self.counts.get(name, 0) + 1

    def snapshot(self) -> dict[str, int]:
        """Every known factory, zero when never called, so a new call site shows as a diff."""
        names = [*_FUNCTION_FACTORIES, *_CLASS_FACTORIES, *_FAKE_CLASSES]
        return {name: self.counts.get(name, 0) for name in sorted(names)}


def _resolve(path: str) -> tuple[Any, str, Any]:
    module_name, _, attr = path.rpartition(".")
    module = importlib.import_module(module_name)
    return module, attr, getattr(module, attr)


def _function_wrapper(name: str, counter: FactoryCounter, original: Callable[..., Any]) -> Any:
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        counter.hit(name)
        if name == "create_cosmos_client":
            return counter.fake_cosmos
        if name == "create_eventhub_producer":
            return _FakeProducer()
        if name in ("create_eventhub_consumer", "create_checkpoint_store"):
            raise AssertionError(f"{name} is never called by the API composition")
        return original(*args, **kwargs)  # constructors without construction-time I/O

    wrapper.__name__ = getattr(original, "__name__", name)
    wrapper.__qualname__ = getattr(original, "__qualname__", name)
    return wrapper


class _FakeSyncContainer:
    """Container proxy of the sync Cosmos stand-in (never queried)."""


class _FakeSyncDatabase:
    def get_container_client(self, _name: str) -> _FakeSyncContainer:
        return _FakeSyncContainer()


class _FakeSyncCosmos:
    """The synchronous Cosmos client the price store builds; its real constructor connects."""

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.closed = False

    def get_database_client(self, _name: str) -> _FakeSyncDatabase:
        return _FakeSyncDatabase()

    def close(self) -> None:
        self.closed = True


def _fake_class_wrapper(name: str, counter: FactoryCounter) -> type:
    def init(self: Any, *args: Any, **kwargs: Any) -> None:
        counter.hit(name)
        _FakeSyncCosmos.__init__(self, *args, **kwargs)

    return type("CosmosClient", (_FakeSyncCosmos,), {"__init__": init, "__module__": __name__})


def _class_wrapper(name: str, counter: FactoryCounter, original: type) -> type:
    """A counting subclass; ``isinstance`` against the original still holds."""

    def init(self: Any, *args: Any, **kwargs: Any) -> None:
        counter.hit(name)
        original.__init__(self, *args, **kwargs)

    return type(original.__name__, (original,), {"__init__": init, "__module__": __name__})


#: counter name -> dotted definition path. Classes are wrapped by subclassing.
_FUNCTION_FACTORIES: dict[str, str] = {
    "create_cosmos_client": "neurosphere_core.clients.factories.create_cosmos_client",
    "create_eventhub_producer": "neurosphere_core.clients.factories.create_eventhub_producer",
    "create_eventhub_consumer": "neurosphere_core.clients.factories.create_eventhub_consumer",
    "create_checkpoint_store": "neurosphere_core.clients.factories.create_checkpoint_store",
    "create_search_client": "neurosphere_core.search.azure.client.create_search_client",
}
#: Constructors that would open a connection at construction: replaced by a counting fake.
_FAKE_CLASSES: dict[str, str] = {
    "cosmos.CosmosClient.sync": "azure.cosmos.CosmosClient",
}
_CLASS_FACTORIES: dict[str, str] = {
    "DefaultAzureCredential.aio": "azure.identity.aio.DefaultAzureCredential",
    "DefaultAzureCredential.sync": "azure.identity.DefaultAzureCredential",
    "blob.ContainerClient": "azure.storage.blob.aio.ContainerClient",
}


def _replace_everywhere(
    original: object, replacement: object, *, skip_sdk_internals: bool = False
) -> list[tuple[dict[str, Any], str]]:
    """Swap ``original`` for ``replacement`` in every module namespace that holds it.

    ``skip_sdk_internals`` leaves ``azure.*`` modules alone (a class refers to itself by name
    inside its own module, ``super(Cls, self)``); the public re-export is patched by the caller.
    """
    swapped: list[tuple[dict[str, Any], str]] = []
    for module_name, module in list(sys.modules.items()):
        if skip_sdk_internals and module_name.split(".")[0] == "azure":
            continue
        namespace = getattr(module, "__dict__", None)
        if not isinstance(namespace, dict):
            continue
        for key, value in list(namespace.items()):
            if value is original:
                namespace[key] = replacement
                swapped.append((namespace, key))
    return swapped


def _sweep_stale_wrappers(originals: Mapping[int, object]) -> None:
    """Undo wrappers that leaked into modules first imported WHILE the patches were active.

    Such a module bound the wrapper by itself (``from ... import create_cosmos_client``), so
    it is not in the restore list and would count into a dead counter in every later profile.
    """
    for module in list(sys.modules.values()):
        namespace = getattr(module, "__dict__", None)
        if not isinstance(namespace, dict):
            continue
        for key, value in list(namespace.items()):
            original = originals.get(id(value))
            if original is not None:
                namespace[key] = original


@contextmanager
def factory_patches(fake_cosmos: FakeCosmosClient) -> Iterator[FactoryCounter]:
    """Count every call to the client factories wherever they were imported; restore after."""
    counter = FactoryCounter(fake_cosmos)
    restore: list[tuple[dict[str, Any], str, object]] = []
    originals: dict[int, object] = {}  # id(wrapper) -> the real factory
    keep_alive: list[object] = []  # ids stay unique while the wrappers live
    try:
        every = {**_FUNCTION_FACTORIES, **_CLASS_FACTORIES, **_FAKE_CLASSES}
        for name, path in every.items():
            module, attr, original = _resolve(path)
            is_function = name in _FUNCTION_FACTORIES
            if is_function:
                replacement: object = _function_wrapper(name, counter, original)
            elif name in _FAKE_CLASSES:
                replacement = _fake_class_wrapper(name, counter)
            else:
                replacement = _class_wrapper(name, counter, original)
            swapped = _replace_everywhere(original, replacement, skip_sdk_internals=not is_function)
            if not is_function and not any(ns is module.__dict__ for ns, _ in swapped):
                swapped.append((module.__dict__, attr))  # the public SDK module
                module.__dict__[attr] = replacement
            restore.extend((namespace, key, original) for namespace, key in swapped)
            originals[id(replacement)] = original
            keep_alive.append(replacement)
        yield counter
    finally:
        for namespace, key, original in reversed(restore):
            namespace[key] = original
        _sweep_stale_wrappers(originals)


# ---------------------------------------------------------------------------------------------
# recording
# ---------------------------------------------------------------------------------------------


def _route_lines(app: Any) -> list[str]:
    """``"METHODS path name"`` per route, flattened through included routers, in order."""
    lines: list[str] = []
    for context in iter_route_contexts(app.routes):
        effective = getattr(context, "starlette_route", None) or context
        methods = getattr(effective, "methods", None)
        verb = ",".join(sorted(methods)) if methods else type(context.original_route).__name__
        path = getattr(effective, "path", "")
        name = getattr(effective, "name", None) or getattr(context.original_route, "name", "")
        lines.append(f"{verb} {path} {name}")
    return lines


def _components(registry: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for status in registry.snapshot():
        out[status.name] = {
            "state": status.state,
            "reason": status.reason,
            "required": status.required,
            "step": status.step,
        }
    return dict(sorted(out.items()))


@contextmanager
def _no_outbound_network() -> Iterator[None]:
    """Fail loudly on any non-loopback connect (loopback is the event loop's own socketpair)."""
    original = socket.socket.connect

    def guarded(self: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError("the composition snapshot must not open a network connection")
        return original(self, address)

    socket.socket.connect = guarded  # type: ignore[method-assign]
    try:
        yield
    finally:
        socket.socket.connect = original  # type: ignore[method-assign]


def azurite_connection_string() -> str:
    """The development-storage connection string, assembled at runtime (no literal key)."""
    probe = ContainerClient.from_connection_string("UseDevelopmentStorage" + "=true;", "probe")
    credential = probe.credential
    name = credential.account_name  # type: ignore[union-attr]
    secret = credential.account_key  # type: ignore[union-attr]
    endpoint = probe.primary_endpoint.rsplit("/", 1)[0]
    return (
        "DefaultEndpointsProtocol=http;"
        + f"AccountName={name};"
        + f"AccountKey={secret};"
        + f"BlobEndpoint={endpoint};"
    )


def _validator(cloud: CloudName, clock: FakeClock) -> JwtValidator:
    """``authz_helpers.make_validator`` for the profile's cloud (it is Commercial-only)."""
    config = JwtConfig(
        env="local",
        cloud=cloud,
        tenant_id=TENANT,
        audiences=(AUDIENCE,),
        dev_issuer=dev_issuer().trust(),
    )
    fetcher = StandInJwksFetcher(entra_jwks_uri(cloud, TENANT))
    jwks = JwksCache(fetcher, clock=clock, ttl_seconds=3600, min_refresh_interval_seconds=300)
    return JwtValidator(config, jwks, clock=clock)


_CLEARED_ENV_PREFIXES = ("NS_", "AZURE_", "IDENTITY_", "MSI_", "IMDS_")


def _clear_ns_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear ``NS_*`` and the SDK identity variables so construction ignores the environment."""
    for name in sorted(os.environ):
        if name.startswith(_CLEARED_ENV_PREFIXES) or name == "AZURE_TOKEN_CREDENTIALS":
            monkeypatch.delenv(name, raising=False)


def _instrument(
    builders: Sequence[BuilderSpec], order: list[str], shared_out: dict[str, object]
) -> tuple[BuilderSpec, ...]:
    """Wrap each builder to log the order it runs in; append a capture builder for shared keys."""
    wrapped: list[BuilderSpec] = []
    for spec in builders:

        def build(ctx: BuildContext, spec: BuilderSpec = spec) -> None:
            order.append(spec.name)
            spec.build(ctx)

        wrapped.append(BuilderSpec(spec.name, spec.components, build))

    def capture(ctx: BuildContext) -> None:
        shared_out.update(getattr(ctx, "_state").shared)  # noqa: B009 - the whole shared map

    wrapped.append(BuilderSpec(_CAPTURE, (), capture))
    return tuple(wrapped)


def compose_and_record(
    profile: Profile,
    monkeypatch: pytest.MonkeyPatch,
    *,
    builders: Sequence[BuilderSpec] | None = None,
) -> dict[str, Any]:
    """Compose the API for ``profile`` (default builders) and return the snapshot document."""
    _clear_ns_env(monkeypatch)
    monkeypatch.setenv("NS_ENV", "local")
    monkeypatch.setenv("NS_CLOUD", profile.cloud)
    configure_auth_env(monkeypatch)
    for key, value in profile.env.items():
        monkeypatch.setenv(key, value)
    if profile.blob:
        monkeypatch.setenv("NS_BLOB_CONNECTION_STRING", azurite_connection_string())
    # The stored-settings snapshot is cached per process: whichever profile ran first would pay
    # the one ``create_cosmos_client`` read and every later profile would not.
    PROCESS_CACHE.clear()
    clock = FakeClock()
    fake = FakeCosmosClient()
    overrides = CompositionOverrides(
        authenticator=_validator(CloudName(profile.cloud), clock),
        clock=clock,
        cosmos_client_factory=None if profile.cosmos_from_settings else (lambda: fake),
    )
    order: list[str] = []
    shared: dict[str, object] = {}
    specs = _instrument(default_builders() if builders is None else builders, order, shared)
    settings = Settings()
    with factory_patches(fake) as counter, _no_outbound_network():
        app = create_app(settings)
        # The opt-in bootstraps ``main.create`` runs before ``compose_app``, in the same order.
        # They build the Event Hubs publisher, the scan credential and the apply Cosmos stores.
        configure_ingest_from_settings(app, settings)
        configure_scan_from_settings(app, settings)
        configure_apply_from_settings(app, settings)
        registry = compose_app(app, settings, overrides, builders=specs, env_probes=())
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/readyz")
        ready = {"status_code": response.status_code, "body": response.json()}
        calls = counter.snapshot()
    state_dict: dict[str, object] = dict(getattr(app.state, "_state"))  # noqa: B009
    return {
        "profile": profile.name,
        "components": _components(registry),
        "readyz": ready,
        "builders": [name for name in order if name != _CAPTURE],
        "state": {name: _describe(state_dict[name]) for name in sorted(state_dict)},
        "shared": {name: _describe(shared[name]) for name in sorted(shared)},
        "routes": _route_lines(app),
        "factory_calls": calls,
    }


def record_profile(
    profile: Profile,
    monkeypatch: pytest.MonkeyPatch,
    *,
    builders: Sequence[BuilderSpec] | None = None,
) -> dict[str, Any]:
    return compose_and_record(profile, monkeypatch, builders=builders)
