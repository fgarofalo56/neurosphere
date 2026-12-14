"""Per-kind binding hook (PRP-117, clarification 13): extra ports a connector kind may receive.

A package may declare an entry in the group ``neurosphere.connector_bindings`` (entry name equals
the ``connector_kind``; the object is a :class:`ConnectorBinding`). The runner discovers it at
start and hands the result to that kind's ``RunContext``:

* ``targets(env)`` -> the identities or references the connector should look up, placed in
  ``RunContext.extras["targets"]``;
* ``inventory(env)`` -> the :class:`InventoryPorts` the kind may use, placed in
  ``RunContext.inventory`` (create) and ``extras["update_fields"]`` / ``extras["upsert_edges"]``.
  The runner builds the sinks (tenancy checked, audited) and passes them in ``env.sinks``; a
  binding returns all of them or fewer, never anything of its own making. Without an
  ``inventory`` hook the kind gets the create-only sink and nothing else;
* ``extras(env)`` -> named ports placed in ``RunContext.extras`` beside the keys above.

Each hook may be a plain function or a coroutine function. This is a protocol module: it imports
no vendor SDK and no store code. A connector never holds a store client.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from neurosphere_connector.health import Clock
from neurosphere_connector.sinks import InventorySink

if TYPE_CHECKING:
    from neurosphere_core.catalog.protocol import CatalogEntity

__all__ = [
    "EXTRA_TARGETS",
    "EXTRA_UPDATE_FIELDS",
    "EXTRA_UPSERT_EDGES",
    "RESERVED_EXTRA_KEYS",
    "BindingEnvironment",
    "CatalogReadView",
    "ConnectorBinding",
    "EdgeUpsertSink",
    "EntityFieldSink",
    "InventoryPorts",
]

#: Keys of ``RunContext.extras`` the runner fills from the binding; ``extras()`` may not use them.
EXTRA_TARGETS = "targets"
EXTRA_UPDATE_FIELDS = "update_fields"
EXTRA_UPSERT_EDGES = "upsert_edges"
RESERVED_EXTRA_KEYS = frozenset({EXTRA_TARGETS, EXTRA_UPDATE_FIELDS, EXTRA_UPSERT_EDGES})


@runtime_checkable
class EntityFieldSink(Protocol):
    """Sets named fields on an EXISTING entity; never creates one. ETag checked."""

    async def update_fields(
        self,
        *,
        entity_id: str,
        fields: Mapping[str, object],
        expected_etag: str | None = None,
    ) -> bool:
        """Set ``fields``; False (and nothing changes) when the entity is absent or equal.

        Identity, tenancy, lifecycle and version fields are refused. A stale ``expected_etag``
        raises ``stale_version``.
        """
        ...


@runtime_checkable
class EdgeUpsertSink(Protocol):
    """Upserts and end-dates catalog edges; the connector never holds a store client."""

    async def upsert(self, edge: Mapping[str, object]) -> str:
        """Create or update one edge document.

        ``created``, ``updated``, ``unchanged`` or ``protected``. ``protected`` means an edge
        with this id exists that is not this connector's own (declared, curated, locked, curated
        by a steward or written by another source): nothing was written. A relation a connector
        may not observe, a ``curated`` or locked edge, or provenance other than ``import`` or
        ``observed_access`` from this config or kind is refused (``forbidden``).
        """
        ...

    async def end_date(self, *, edge_id: str, ended_at: str) -> bool:
        """Set ``validity.valid_to``.

        False when the edge is absent, already ended, or not this connector's own.
        """
        ...


@dataclass(frozen=True)
class InventoryPorts:
    """The inventory ports of one run. ``create`` is always present (create-only)."""

    create: InventorySink
    update_fields: EntityFieldSink | None = None
    upsert_edges: EdgeUpsertSink | None = None


@runtime_checkable
class CatalogReadView(Protocol):
    """A bounded read view of the catalog in the worker's derived scope (never a write path)."""

    async def get_entity(self, entity_id: str) -> CatalogEntity | None: ...

    async def list_entities(
        self, *, entity_type: str, domain_ids: Sequence[str] | None = None, limit: int = 200
    ) -> Sequence[CatalogEntity]:
        """At most ``limit`` (500 max) entities of one type, in scope and in ``domain_ids``."""
        ...


@dataclass(frozen=True)
class BindingEnvironment:
    """What a binding hook sees. ``sinks`` are the runner-built, guarded ports for this config."""

    catalog: CatalogReadView
    clock: Clock
    customer_id: str
    config_id: str
    sinks: InventoryPorts


HookResult = Awaitable[Sequence[str]] | Sequence[str]


@dataclass(frozen=True)
class ConnectorBinding:
    """Optional per-kind ports. ``kind`` must equal the entry name or the runner refuses it."""

    kind: str
    targets: Callable[[BindingEnvironment], HookResult] | None = None
    inventory: Callable[[BindingEnvironment], InventoryPorts | Awaitable[InventoryPorts]] | None = (
        None
    )
    extras: (
        Callable[[BindingEnvironment], Mapping[str, object] | Awaitable[Mapping[str, object]]]
        | None
    ) = None
