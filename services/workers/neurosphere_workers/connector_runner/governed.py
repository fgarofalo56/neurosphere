"""Allow-lists for what a connector may write through the runner sinks (PRP-117).

A connector is third-party-facing code fed by vendor data, so the runner is the guard and the
default is deny. Fields and edges that carry a governance decision (approval, classification,
ownership, grants, curation) change only through the platform-control action or a steward, never
through a connector, whatever a vendor payload says.

A refusal is ``forbidden`` with reason ``connector_governed_write_refused`` and a fixed message: no
field name, value or id is echoed. Every check here is pure, so a refusal happens before any audit
``before`` record and before any store call.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any, Final

from neurosphere_core.errors import ForbiddenError

__all__ = [
    "CREATABLE_TYPES",
    "EDGE_METHODS",
    "EDGE_RELATIONS",
    "GOVERNED_FIELDS",
    "GOVERNED_WRITE_REFUSED",
    "UPDATABLE_FIELDS",
    "check_create_attributes",
    "check_create_type",
    "check_incoming_edge",
    "check_relation",
    "check_update",
    "entity_type_of",
    "merge_attributes",
    "owns_edge",
    "refused",
]

GOVERNED_WRITE_REFUSED: Final = "connector_governed_write_refused"

#: Entity types a connector may create (as ``draft``). ``workload_identity`` reaches
#: ``ENTITY_MODELS`` with PRP-118; naming it here earlier is harmless (it is refused as unknown).
CREATABLE_TYPES: Final = frozenset(
    {"agent", "model_deployment", "grounding_source", "tool", "service", "workload_identity"}
)

#: Governance decisions: never set by a connector, on create or update, at any depth of a value.
GOVERNED_FIELDS: Final = frozenset(
    {
        "approval",
        "classification",
        "sensitivity_categories",
        "contains_personal_data",
        "owner_id",
        "current_version_id",
    }
)

#: The only fields a connector may change on an existing entity, per entity type.
UPDATABLE_FIELDS: Final[Mapping[str, frozenset[str]]] = {
    "grounding_source": frozenset({"external_labels"}),
    "workload_identity": frozenset({"attributes"}),
}

#: Relations a connector may observe. ``grants_access_to``, ``owned_by`` and ``supersedes`` are
#: decisions of an owner or a steward.
EDGE_RELATIONS: Final = frozenset(
    {
        "runs_as",
        "entitled_to",
        "depends_on",
        "uses_model",
        "grounded_by",
        "reads",
        "writes",
        "invokes",
        "delegates_to",
    }
)
#: Provenance methods of a connector-written edge.
EDGE_METHODS: Final = frozenset({"import", "observed_access"})

_MAX_DEPTH: Final = 8


def refused() -> ForbiddenError:
    return ForbiddenError("the connector may not write this", reason=GOVERNED_WRITE_REFUSED)


def _name(key: object) -> str:
    return str(key).strip().lower()


def _has_governed_key(value: object, depth: int = 0) -> bool:
    """True when a governed name appears as a key at any depth (too deep counts as true)."""
    if depth > _MAX_DEPTH:
        return True
    if isinstance(value, Mapping):
        items: Mapping[object, object] = value
        return any(
            _name(key) in GOVERNED_FIELDS or _has_governed_key(inner, depth + 1)
            for key, inner in items.items()
        )
    if isinstance(value, list | tuple):
        return any(_has_governed_key(inner, depth + 1) for inner in value)
    return False


def entity_type_of(canonical_id: str) -> str:
    """The ``<type>`` segment of ``<cloud>:<customer>:<source>:<type>:<id>`` (empty if absent)."""
    parts = canonical_id.split(":", 4)
    return parts[3] if len(parts) == 5 else ""


def check_create_type(entity_kind: str) -> None:
    if entity_kind not in CREATABLE_TYPES:
        raise refused()


def check_create_attributes(attributes: Mapping[str, Any]) -> None:
    """A governed name is refused as a field, as a bag key and nested inside any value."""
    if _has_governed_key(attributes):
        raise refused()


def check_update(entity_id: str, fields: Mapping[str, object]) -> str:
    """Refuse unless every field is on the allow-list of the entity type named by ``entity_id``."""
    entity_type = entity_type_of(entity_id)
    allowed = UPDATABLE_FIELDS.get(entity_type)
    if allowed is None or not fields:
        raise refused()
    if any(name not in allowed for name in fields) or _has_governed_key(fields):
        raise refused()
    return entity_type


def merge_attributes(stored: object, incoming: Mapping[str, Any]) -> dict[str, Any]:
    """The stored attribute bag with the incoming keys set (``None`` removes a key).

    A connector updates its own keys and never drops a key somebody else put there.
    ``discovered_from`` is set once by the runner at creation and is not changed here.
    """
    merged: dict[str, Any] = dict(stored) if isinstance(stored, Mapping) else {}
    for key, value in incoming.items():
        if key == "discovered_from":
            continue
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


def check_relation(relation_type: object) -> None:
    if not isinstance(relation_type, str) or relation_type not in EDGE_RELATIONS:
        raise refused()


def _lock_or_curation(edge: Mapping[str, Any]) -> bool:
    lock = edge.get("lock")
    locked = isinstance(lock, Mapping) and bool(lock.get("locked"))
    return edge.get("status") == "curated" or locked or edge.get("curation") is not None


def check_incoming_edge(edge: Mapping[str, Any], source_ids: Collection[str | None]) -> str:
    """Refuse a connector edge that claims a steward state or foreign provenance.

    ``edge`` is the normalised (JSON mode) edge. Returns its ``provenance.source_id``.
    """
    check_relation(edge.get("relation_type"))
    provenance = edge.get("provenance")
    if not isinstance(provenance, Mapping) or _lock_or_curation(edge):
        raise refused()
    source = provenance.get("source_id")
    if provenance.get("method") not in EDGE_METHODS or source not in source_ids:
        raise refused()
    return str(source)


def owns_edge(
    stored: Mapping[str, Any], source_ids: Collection[str | None], source_id: str | None = None
) -> bool:
    """True when ``stored`` is a connector-written edge that no steward has touched.

    ``source_id`` (when given) must equal the stored provenance source: an edge another connector
    or a declaration wrote is never changed or end-dated here.
    """
    provenance = stored.get("provenance")
    if not isinstance(provenance, Mapping) or _lock_or_curation(stored):
        return False
    source = provenance.get("source_id")
    if source not in source_ids or provenance.get("method") not in EDGE_METHODS:
        return False
    return source_id is None or source == source_id
