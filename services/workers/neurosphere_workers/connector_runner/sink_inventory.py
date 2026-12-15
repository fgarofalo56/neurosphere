"""Runner-built create-only ``InventorySink`` (PRP-117; pattern: ``foundry_discovery/poller.py``).

Entities are created as ``draft`` marked ``attributes.discovered_from = <connector kind>`` and
ONLY if absent: an existing entity (curated, declared or discovered elsewhere) is never read back
into an update. A create race counts as existing. An existing entity that was not discovered by
this kind is counted as a collision and left untouched. Each create is tenancy checked, fenced by
the lease and audited.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, cast

from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.catalog.repo.documents import ENTITY_MODELS, parse_entity
from neurosphere_core.catalog.rules import format_timestamp
from neurosphere_core.errors import InvalidSchemaError
from pydantic import ValidationError

from neurosphere_workers.connector_runner.audit import EstateAuditor, ScopeSource
from neurosphere_workers.connector_runner.governed import (
    check_create_attributes,
    check_create_type,
)
from neurosphere_workers.connector_runner.lease import LeaseHandle
from neurosphere_workers.connector_runner.tenancy import TenancyGuard

__all__ = ["INVENTORY_INVALID", "PROTECTED_FIELDS", "InventoryStats", "RunnerInventorySink"]

INVENTORY_INVALID: Final = "inventory_entity_invalid"
#: Identity, tenancy, lifecycle and version fields: set by the runner, never by a connector.
PROTECTED_FIELDS: Final = frozenset(
    {
        "schema_version",
        "id",
        "entity_type",
        "version",
        "etag",
        "cloud",
        "customer_id",
        "domain_id",
        "lifecycle_status",
        "created_at",
        "updated_at",
    }
)
_SEGMENT: Final = re.compile(r"[a-z0-9._/=-]{1,200}")


@dataclass(slots=True)
class InventoryStats:
    created: int = 0
    existing: int = 0
    collisions: int = 0


def _invalid() -> InvalidSchemaError:
    return InvalidSchemaError("the discovered entity is not valid", reason=INVENTORY_INVALID)


def _owner(entity: Any) -> str | None:
    root = getattr(getattr(entity, "attributes", None), "root", None)
    if not isinstance(root, dict):
        return None
    found = cast("dict[str, Any]", root).get("discovered_from")
    return found if isinstance(found, str) else None


class RunnerInventorySink:
    def __init__(
        self,
        *,
        repository: CatalogRepository,
        scopes: ScopeSource,
        guard: TenancyGuard,
        handle: LeaseHandle,
        auditor: EstateAuditor,
        connector_kind: str,
        domain_id: str,
        clock: Callable[[], datetime],
    ) -> None:
        guard.check_domain(domain_id)
        self._repo = repository
        self._scopes = scopes
        self._guard = guard
        self._handle = handle
        self._auditor = auditor
        self._kind = connector_kind
        self._domain = domain_id
        self._clock = clock
        self.stats = InventoryStats()

    def _document(
        self, entity_kind: str, natural_key: str, attributes: Mapping[str, Any]
    ) -> dict[str, Any]:
        model = ENTITY_MODELS.get(entity_kind)
        segment = natural_key.strip().lower()
        if model is None or not _SEGMENT.fullmatch(segment):
            raise _invalid()
        fields = {(f.alias or name) for name, f in model.model_fields.items()}
        now = format_timestamp(self._clock())
        doc: dict[str, Any] = {
            "schema_version": "1.0.0",
            "id": (
                f"{self._guard.cloud}:{self._guard.customer_id}:"
                f"{self._kind}:{entity_kind}:{segment}"
            ),
            "entity_type": entity_kind,
            "version": 1,
            "etag": "pending",  # the repository assigns the real ETag
            "lifecycle_status": "draft",
            "created_at": now,
            "updated_at": now,
            "cloud": self._guard.cloud,
            "customer_id": self._guard.customer_id,
        }
        if "domain_id" in fields:
            doc["domain_id"] = self._domain
        bag: dict[str, Any] = {"discovered_from": self._kind}
        for key, value in attributes.items():
            if key in PROTECTED_FIELDS:
                raise _invalid()
            if key in fields:
                doc[key] = value
            else:
                bag[key] = value
        if "attributes" in fields:
            doc["attributes"] = bag
        return doc

    async def create(
        self, *, entity_kind: str, natural_key: str, attributes: Mapping[str, Any]
    ) -> bool:
        check_create_type(entity_kind)
        check_create_attributes(attributes)
        doc = self._document(entity_kind, natural_key, attributes)
        try:
            entity = parse_entity(doc)
        except (ValidationError, InvalidSchemaError):
            raise _invalid() from None
        self._guard.check_canonical_id(entity.id)
        self._handle.ensure()
        scope = await self._scopes.get()
        found = await self._repo.get_entity(scope, entity.id)
        if found is not None:
            self._count_existing(found)
            return False

        async def write() -> bool:
            self._handle.ensure()
            try:
                await self._repo.create_entity(scope, entity)
            except InvalidSchemaError:
                raced = await self._repo.get_entity(scope, entity.id)
                if raced is None:
                    raise
                self._count_existing(raced)
                return False
            return True

        created = await self._auditor.mutate(
            operation="estate.inventory.create",
            domain_id=self._domain,
            canonical_id=entity.id,
            entity_type=entity_kind,
            mutate=write,
            detail="estate.inventory.create",
        )
        if created:
            self.stats.created += 1
        return created

    def _count_existing(self, found: Any) -> None:
        self.stats.existing += 1
        if _owner(found) != self._kind:
            self.stats.collisions += 1
