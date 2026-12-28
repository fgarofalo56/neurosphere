"""Runner-built ``EdgeUpsertSink`` (PRP-117): upsert and end-date catalog edges.

The connector never holds a store client. Every edge (id, both endpoints, domain, customer, cloud)
is checked against the config's tenancy; an update is ETag-checked and keeps prior evidence
(evidence is append-only); only the relations and provenance ``governed`` allows are written, and
an existing edge that is not this connector's own (declared, another source, curated, locked or
curated by a steward) is never changed or end-dated: ``upsert`` returns ``protected`` and counts
it; an edge whose content did not change is left alone (``unchanged``,
only ``last_observed`` moved). Mutations are fenced by the lease and audited.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.catalog.repo.documents import parse_edge
from neurosphere_core.catalog.rules import format_timestamp, parse_timestamp
from neurosphere_core.errors import InvalidSchemaError
from pydantic import ValidationError

from neurosphere_workers.connector_runner.audit import EstateAuditor, ScopeSource
from neurosphere_workers.connector_runner.governed import check_incoming_edge, owns_edge
from neurosphere_workers.connector_runner.lease import LeaseHandle
from neurosphere_workers.connector_runner.tenancy import TenancyGuard

__all__ = ["EDGE_INVALID", "EdgeStats", "RunnerEdgeSink"]

EDGE_INVALID: Final = "edge_invalid"
_VOLATILE = frozenset({"last_observed", "updated_at", "version", "etag"})
#: Kept from the stored edge (or merged separately). Every other field comes from the new
#: observation, so a relation-specific field such as ``entitled_to.entitlements`` is updated
#: without this sink having to know it.
_KEPT = frozenset(
    {
        "schema_version",
        "id",
        "relation_type",
        "version",
        "etag",
        "source_id",
        "target_id",
        "cloud",
        "customer_id",
        "domain_id",
        "first_observed",
        "created_at",
        "updated_at",
        "lock",
        "curation",
        "evidence_ids",
        "security_evidence_ids",
        "validity",
    }
)


@dataclass(slots=True)
class EdgeStats:
    #: writes skipped because the stored edge is not this connector's own
    protected: int = 0


def _invalid() -> InvalidSchemaError:
    return InvalidSchemaError("the edge is not valid", reason=EDGE_INVALID)


def _union(old: list[str], new: list[str]) -> list[str]:
    return [*old, *(item for item in new if item not in old)]


def overlay(old: Mapping[str, Any], new: Mapping[str, Any]) -> dict[str, Any]:
    """The stored edge with the new observation applied (evidence is append-only)."""
    merged = {**old, **{key: value for key, value in new.items() if key not in _KEPT}}
    merged["evidence_ids"] = _union(old["evidence_ids"], new["evidence_ids"])
    merged["security_evidence_ids"] = _union(
        old["security_evidence_ids"], new["security_evidence_ids"]
    )
    merged["validity"] = {
        "valid_from": old["validity"]["valid_from"],
        "valid_to": new["validity"].get("valid_to"),
    }
    return merged


def _content(edge: Mapping[str, Any]) -> dict[str, Any]:
    """What counts as a change: not the bookkeeping, nor when the observation was recorded."""
    out = {key: value for key, value in edge.items() if key not in _VOLATILE}
    provenance = out.get("provenance")
    if isinstance(provenance, Mapping):
        out["provenance"] = {k: v for k, v in provenance.items() if k != "recorded_at"}
    return out


class RunnerEdgeSink:
    def __init__(
        self,
        *,
        repository: CatalogRepository,
        scopes: ScopeSource,
        guard: TenancyGuard,
        handle: LeaseHandle,
        auditor: EstateAuditor,
        clock: Callable[[], datetime],
        connector_kind: str | None = None,
    ) -> None:
        self._repo = repository
        self._scopes = scopes
        self._guard = guard
        self._handle = handle
        self._auditor = auditor
        self._clock = clock
        # Provenance sources a connector edge may carry: this config id or the connector kind.
        self._sources = (guard.connector_id, connector_kind)
        self.stats = EdgeStats()

    def _check(self, body: Mapping[str, Any]) -> None:
        for key in ("id", "source_id", "target_id"):
            value = body.get(key)
            if not isinstance(value, str):
                raise _invalid()
            self._guard.check_canonical_id(value)
        self._guard.check_domain(str(body.get("domain_id")))
        self._guard.check_customer_cloud(str(body.get("customer_id")), str(body.get("cloud")))

    async def upsert(self, edge: Mapping[str, Any]) -> str:
        body = dict(edge)
        try:
            normalised: dict[str, Any] = parse_edge(dict(body)).model_dump(mode="json")
        except (ValidationError, InvalidSchemaError):
            raise _invalid() from None
        incoming_source = check_incoming_edge(normalised, self._sources)
        self._check(body)
        self._handle.ensure()
        scope = await self._scopes.get()
        edge_id = str(body["id"])
        existing = await self._repo.get_edge(scope, edge_id)
        etag: str | None = None
        outcome = "created"
        if existing is not None:
            old: dict[str, Any] = existing.model_dump(mode="json")
            self._check(old)
            if not owns_edge(old, self._sources, incoming_source):
                self.stats.protected += 1
                return "protected"
            merged = overlay(old, normalised)
            if _content(merged) == _content(old):
                return "unchanged"
            merged["updated_at"] = format_timestamp(self._clock())
            body = merged
            etag = str(old["etag"])
            outcome = "updated"
        try:
            parsed = parse_edge(body)
        except (ValidationError, InvalidSchemaError):
            raise _invalid() from None
        expected = etag

        async def write() -> str:
            self._handle.ensure()
            await self._repo.put_edge(scope, parsed, expected)
            return outcome

        return await self._auditor.mutate(
            operation="estate.edge.upsert",
            domain_id=str(body["domain_id"]),
            canonical_id=edge_id,
            entity_type=str(body["relation_type"]),
            mutate=write,
            detail=f"estate.edge.{outcome}",
        )

    async def end_date(self, *, edge_id: str, ended_at: str) -> bool:
        self._guard.check_canonical_id(edge_id)
        self._handle.ensure()
        scope = await self._scopes.get()
        existing = await self._repo.get_edge(scope, edge_id)
        if existing is None:
            return False
        old: dict[str, Any] = existing.model_dump(mode="json")
        self._check(old)
        # Only the config that wrote an edge ends it: a second config of the same kind does not.
        if not owns_edge(old, self._sources, self._guard.connector_id):
            self.stats.protected += 1
            return False
        if old["validity"].get("valid_to") is not None:
            return False
        try:
            if parse_timestamp(ended_at) <= parse_timestamp(old["validity"]["valid_from"]):
                raise _invalid()
        except ValueError:
            raise _invalid() from None
        old["validity"] = {"valid_from": old["validity"]["valid_from"], "valid_to": ended_at}
        old["updated_at"] = format_timestamp(self._clock())
        try:
            parsed = parse_edge(old)
        except (ValidationError, InvalidSchemaError):
            raise _invalid() from None
        etag = str(existing.etag.root if hasattr(existing.etag, "root") else existing.etag)

        async def write() -> bool:
            self._handle.ensure()
            await self._repo.put_edge(scope, parsed, etag)
            return True

        return await self._auditor.mutate(
            operation="estate.edge.end_date",
            domain_id=str(old["domain_id"]),
            canonical_id=edge_id,
            entity_type=str(old["relation_type"]),
            mutate=write,
            detail="estate.edge.end_date",
        )
