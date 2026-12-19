"""Role and permission -> (plane, access) map, and the ``Entitlement`` builder (PRP-118).

The map is data (``data/role_access.yaml``) with a source and retrieval note per row. A role or
permission that is not in it maps to ``access: admin`` with ``access_reason: unmapped_role``
(GD-33): "who could" over-reports rather than under-reports. Nothing maps to ``read`` by default.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Literal

import yaml
from neurosphere_contracts.catalog.v1.entitlement import Entitlement

from neurosphere_core.catalog.identity.observations import EntitlementObservation
from neurosphere_core.catalog.rules import format_timestamp

__all__ = [
    "ROLE_ACCESS_FILE",
    "UNMAPPED_ROLE",
    "RoleAccess",
    "RoleAccessMap",
    "to_entitlement",
]

ROLE_ACCESS_FILE: Final = Path(__file__).parent / "data" / "role_access.yaml"
UNMAPPED_ROLE: Final = "unmapped_role"
_KINDS: Final = (
    "azure_role_assignment",
    "app_role_assignment",
    "delegated_permission_grant",
    "directory_role",
)
Plane = Literal["control", "data"]
Access = Literal["read", "write", "admin"]


@dataclass(frozen=True, slots=True)
class RoleAccess:
    plane: Plane
    access: Access
    name: str | None = None
    reason: str | None = None


def _row(raw: object, sources: Mapping[str, Any]) -> RoleAccess:
    if not isinstance(raw, Mapping):
        raise ValueError("role_access.yaml rows must be mappings")
    plane, access, source = raw.get("plane"), raw.get("access"), raw.get("source")
    if plane not in ("control", "data") or access not in ("read", "write", "admin"):
        raise ValueError("role_access.yaml row needs a valid plane and access")
    if source not in sources:
        raise ValueError("role_access.yaml row names an unknown source")
    name = raw.get("name")
    return RoleAccess(plane=plane, access=access, name=str(name) if name else None)


class RoleAccessMap:
    """Lookup of ``(grant_kind, role_or_permission)``; unknown means admin, never read."""

    def __init__(self, rows: Mapping[str, Mapping[str, RoleAccess]]) -> None:
        # Azure role definition ids compare case-insensitively; Graph permission names exactly.
        self._rows = {
            kind: {
                (key.lower() if kind == "azure_role_assignment" else key): value
                for key, value in table.items()
            }
            for kind, table in rows.items()
        }

    @classmethod
    def load(cls, path: Path = ROLE_ACCESS_FILE) -> RoleAccessMap:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, Mapping):
            raise ValueError("role_access.yaml must be a mapping")
        sources = raw.get("sources")
        if not isinstance(sources, Mapping) or not sources:
            raise ValueError("role_access.yaml needs sources")
        for name, entry in sources.items():
            if not isinstance(entry, Mapping) or not entry.get("url") or not entry.get("retrieved"):
                raise ValueError(f"role_access.yaml source {name} needs url and retrieved")
        rows: dict[str, dict[str, RoleAccess]] = {}
        for kind in _KINDS:
            table = raw.get(kind)
            if not isinstance(table, Mapping):
                raise ValueError(f"role_access.yaml needs a {kind} table")
            rows[kind] = {str(key): _row(value, sources) for key, value in table.items()}
        return cls(rows)

    def lookup(self, grant_kind: str, role_or_permission: str) -> RoleAccess:
        table = self._rows.get(grant_kind, {})
        key = (
            role_or_permission.lower()
            if grant_kind == "azure_role_assignment"
            else (role_or_permission)
        )
        found = table.get(key)
        if found is not None:
            return found
        # Conservative default (GD-33). The plane of an unknown directory permission is data,
        # of an unknown Azure role control (it manages the resource until shown otherwise).
        plane: Plane = "control" if grant_kind == "azure_role_assignment" else "data"
        return RoleAccess(plane=plane, access="admin", reason=UNMAPPED_ROLE)


def to_entitlement(
    obs: EntitlementObservation,
    role_map: RoleAccessMap,
    *,
    first_observed: datetime,
    last_observed: datetime,
    valid_to: datetime | None = None,
) -> Entitlement:
    """The contract fragment for one observation (role name from the map when it has one)."""
    mapped = role_map.lookup(obs.grant_kind, obs.role_or_permission)
    return Entitlement.model_validate(
        {
            "grant_kind": obs.grant_kind,
            "role_or_permission": mapped.name or obs.role_or_permission,
            "role_definition_ref": obs.role_definition_ref,
            "scope_ref": obs.scope_ref,
            "plane": mapped.plane,
            "access": mapped.access,
            "source": obs.source,
            "first_observed": format_timestamp(first_observed),
            "last_observed": format_timestamp(last_observed),
            "valid_to": format_timestamp(valid_to) if valid_to is not None else None,
            "access_reason": mapped.reason,
        }
    )
