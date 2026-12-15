"""Runner-built ``EntityFieldSink`` (PRP-117): set named fields on an EXISTING entity.

Never creates. Only the allow-listed fields of an entity type (``governed.UPDATABLE_FIELDS``) can
change; every other field, governance fields included, is refused before any store call. The
update is ETag-checked (a caller ``expected_etag`` must equal the stored one, else
``stale_version``), the entity must belong to the config's customer, cloud and ``domain_ids``, the
result is revalidated against the entity model, and the mutation is fenced by the lease and audited.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any, Final

from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.catalog.repo.documents import parse_entity
from neurosphere_core.catalog.rules import format_timestamp
from neurosphere_core.errors import InvalidSchemaError, StaleVersionError
from pydantic import ValidationError

from neurosphere_workers.connector_runner.audit import EstateAuditor, ScopeSource
from neurosphere_workers.connector_runner.governed import (
    check_update,
    merge_attributes,
    refused,
)
from neurosphere_workers.connector_runner.lease import LeaseHandle
from neurosphere_workers.connector_runner.tenancy import TenancyGuard

__all__ = ["FIELD_REFUSED", "RunnerEntityFieldSink"]

FIELD_REFUSED: Final = "entity_field_refused"


def _refused() -> InvalidSchemaError:
    return InvalidSchemaError("the field update is not allowed", reason=FIELD_REFUSED)


class RunnerEntityFieldSink:
    def __init__(
        self,
        *,
        repository: CatalogRepository,
        scopes: ScopeSource,
        guard: TenancyGuard,
        handle: LeaseHandle,
        auditor: EstateAuditor,
        clock: Callable[[], datetime],
    ) -> None:
        self._repo = repository
        self._scopes = scopes
        self._guard = guard
        self._handle = handle
        self._auditor = auditor
        self._clock = clock

    async def update_fields(
        self,
        *,
        entity_id: str,
        fields: Mapping[str, object],
        expected_etag: str | None = None,
    ) -> bool:
        # Deny by default: only the per-type allow-list passes, before any store or audit call.
        expected_type = check_update(entity_id, fields)
        self._guard.check_canonical_id(entity_id)
        self._handle.ensure()
        scope = await self._scopes.get()
        current = await self._repo.get_entity(scope, entity_id)
        if current is None:
            return False
        if _text(current.entity_type) != expected_type:
            raise refused()
        domain_id: Any = getattr(current, "domain_id", None)
        domain = getattr(domain_id, "root", domain_id)
        if not isinstance(domain, str):
            raise _refused()
        self._guard.check_domain(domain)
        self._guard.check_customer_cloud(_text(current.customer_id), _text(current.cloud))
        if expected_etag is not None and expected_etag != _text(current.etag):
            raise StaleVersionError(reason="stale_version")
        body: dict[str, Any] = current.model_dump(mode="json")
        changes = dict(fields)
        bag = changes.get("attributes")
        if isinstance(bag, Mapping):
            changes["attributes"] = merge_attributes(body.get("attributes"), bag)
        if all(body.get(name) == value for name, value in changes.items()):
            return False
        body.update(changes)
        body["updated_at"] = format_timestamp(self._clock())
        try:
            updated = parse_entity(body)
        except (ValidationError, InvalidSchemaError):
            raise _refused() from None
        etag = _text(current.etag)

        async def write() -> bool:
            self._handle.ensure()
            await self._repo.update_entity(scope, updated, etag)
            return True

        return await self._auditor.mutate(
            operation="estate.entity.update_fields",
            domain_id=domain,
            canonical_id=entity_id,
            entity_type=_text(current.entity_type),
            mutate=write,
            detail="estate.entity.update_fields",
        )


def _text(value: Any) -> str:
    root = getattr(value, "root", value)
    return str(root)
