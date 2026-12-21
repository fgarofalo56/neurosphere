"""Campaign and attestation stores (PRP-130 item 1).

:class:`AttestationDocuments` is the container-level port (create-only insert, ETag-conditional
replace, point read, bounded query inside one ``/customer_id`` + ``/domain_id`` partition). It has
NO delete: nothing in this package can remove a record. The in-memory twin lives here, the Cosmos
one in :mod:`.cosmos_store`. Typed stores add the record rules:

* :class:`CampaignStore`: ``attestation_campaigns``, id = ``campaign_id``.
* :class:`AttestationStore`: ``attestations``, id = the deterministic obligation id. ``create`` is
  create-only; ``create_if_absent`` makes materialization idempotent; ``replace`` refuses every
  change to an ``attested`` or ``waived`` record (``attestation_sealed``) and any illegal status
  move, and needs the ETag.
"""

from __future__ import annotations

import copy
import itertools
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Protocol, runtime_checkable

from neurosphere_contracts.risk.v1.attestation import Attestation
from pydantic import ValidationError

from neurosphere_core.catalog.attestation.models import (
    ATTESTATION_SEALED,
    DOCUMENT_EXISTS,
    DOCUMENT_MODIFIED,
    AttestationCampaign,
    Obligation,
    ObligationMeta,
    StoredCampaign,
    StoredObligation,
    stale,
)
from neurosphere_core.catalog.attestation.state import check_replace, is_sealed
from neurosphere_core.errors import DependencyTransientError, StaleVersionError

__all__ = [
    "ATTESTATION_DOC_TYPE",
    "CAMPAIGN_DOC_TYPE",
    "MAX_QUERY_LIMIT",
    "AttestationDocuments",
    "AttestationStore",
    "AttestationStores",
    "CampaignStore",
    "DocQuery",
    "InMemoryAttestationDocuments",
    "in_memory_attestation_stores",
]

CAMPAIGN_DOC_TYPE: Final = "attestation_campaign"
ATTESTATION_DOC_TYPE: Final = "attestation"
MAX_QUERY_LIMIT: Final = 200
_STORE_ONLY: Final = frozenset({"id", "doc_type"})
_META_FIELDS: Final = frozenset(ObligationMeta.model_fields)

Row = tuple[dict[str, Any], str]
"""A stored document and its ETag."""


@dataclass(frozen=True, slots=True)
class DocQuery:
    """A bounded query inside one partition. Field names are fixed by the stores, never input."""

    doc_type: str
    equals: Mapping[str, str | int | bool] | None = None
    contains: tuple[str, str] | None = None
    """``(array field, value)``: rows whose array field holds ``value``."""
    order_by: str = "id"
    descending: bool = False
    limit: int = 50
    after_id: str | None = None
    """Keyset paging: only rows whose ``id`` sorts after this (use with ``order_by='id'``)."""


@runtime_checkable
class AttestationDocuments(Protocol):
    """One container. Errors: ``StaleVersionError`` (:data:`DOCUMENT_EXISTS` /
    :data:`DOCUMENT_MODIFIED`); outages are ``DependencyTransientError``."""

    async def read(self, customer_id: str, domain_id: str, doc_id: str) -> Row | None: ...

    async def create(self, document: Mapping[str, Any]) -> Row: ...

    async def replace(self, document: Mapping[str, Any], *, if_match: str) -> Row: ...

    async def query(self, customer_id: str, domain_id: str, query: DocQuery) -> list[Row]: ...


def _sort_key(row: dict[str, Any], field: str) -> tuple[str, str]:
    value = row.get(field)
    return (str(value or ""), str(row.get("id", "")))


class InMemoryAttestationDocuments:
    """Process-local :class:`AttestationDocuments` (``NS_ENV=local`` and tests only)."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, str], Row] = {}
        self._etags = itertools.count(1)

    def _etag(self) -> str:
        return f'"mem-{next(self._etags)}"'

    async def read(self, customer_id: str, domain_id: str, doc_id: str) -> Row | None:
        row = self._rows.get((customer_id, domain_id, doc_id))
        return None if row is None else (copy.deepcopy(row[0]), row[1])

    async def create(self, document: Mapping[str, Any]) -> Row:
        key = (str(document["customer_id"]), str(document["domain_id"]), str(document["id"]))
        if key in self._rows:
            raise StaleVersionError("the document exists", reason=DOCUMENT_EXISTS)
        row = (copy.deepcopy(dict(document)), self._etag())
        self._rows[key] = row
        return copy.deepcopy(row[0]), row[1]

    async def replace(self, document: Mapping[str, Any], *, if_match: str) -> Row:
        key = (str(document["customer_id"]), str(document["domain_id"]), str(document["id"]))
        current = self._rows.get(key)
        if current is None or current[1] != if_match:
            raise StaleVersionError("the document changed", reason=DOCUMENT_MODIFIED)
        row = (copy.deepcopy(dict(document)), self._etag())
        self._rows[key] = row
        return copy.deepcopy(row[0]), row[1]

    async def query(self, customer_id: str, domain_id: str, query: DocQuery) -> list[Row]:
        found: list[Row] = []
        for (customer, domain, _), (doc, etag) in self._rows.items():
            if customer != customer_id or domain != domain_id:
                continue
            if doc.get("doc_type") != query.doc_type:
                continue
            if query.equals and any(doc.get(k) != v for k, v in query.equals.items()):
                continue
            if query.contains is not None:
                field, value = query.contains
                if value not in (doc.get(field) or ()):
                    continue
            if query.after_id is not None and not str(doc["id"]) > query.after_id:
                continue
            found.append((copy.deepcopy(doc), etag))
        found.sort(key=lambda row: _sort_key(row[0], query.order_by), reverse=query.descending)
        return found[: max(1, min(query.limit, MAX_QUERY_LIMIT))]


def _invalid_record() -> DependencyTransientError:
    return DependencyTransientError(
        "a stored attestation record failed validation",
        reason="upstream_invalid",
        upstream_invalid=True,
    )


def _body(document: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in document.items() if k not in _STORE_ONLY and not k.startswith("_")}


class CampaignStore:
    def __init__(self, documents: AttestationDocuments) -> None:
        self._docs = documents

    @staticmethod
    def _document(campaign: AttestationCampaign) -> dict[str, Any]:
        body = campaign.model_dump(mode="json")
        body["id"] = campaign.campaign_id
        body["doc_type"] = CAMPAIGN_DOC_TYPE
        return body

    @staticmethod
    def _stored(row: Row) -> StoredCampaign:
        try:
            return StoredCampaign(AttestationCampaign.model_validate(_body(row[0])), row[1])
        except ValidationError as exc:
            raise _invalid_record() from exc

    async def get(
        self, customer_id: str, domain_id: str, campaign_id: str
    ) -> StoredCampaign | None:
        row = await self._docs.read(customer_id, domain_id, campaign_id)
        if row is None or row[0].get("doc_type") != CAMPAIGN_DOC_TYPE:
            return None
        return self._stored(row)

    async def create(self, campaign: AttestationCampaign) -> StoredCampaign:
        return self._stored(await self._docs.create(self._document(campaign)))

    async def replace(self, campaign: AttestationCampaign, *, if_match: str) -> StoredCampaign:
        current = await self.get(campaign.customer_id, campaign.domain_id, campaign.campaign_id)
        if current is None or current.etag != if_match:
            raise stale(DOCUMENT_MODIFIED, "the campaign changed")
        before = current.campaign
        moves = {"draft": {"draft", "active", "closed"}, "active": {"active", "closed"}}
        if campaign.status not in moves.get(before.status, set()):
            raise stale("attestation_campaign_not_editable", "a closed campaign cannot change")
        return self._stored(await self._docs.replace(self._document(campaign), if_match=if_match))

    async def list(
        self,
        customer_id: str,
        domain_id: str,
        *,
        status: str | None = None,
        limit: int = 50,
        after_id: str | None = None,
    ) -> list[StoredCampaign]:
        query = DocQuery(
            doc_type=CAMPAIGN_DOC_TYPE,
            equals={"status": status} if status else None,
            limit=limit,
            after_id=after_id,
        )
        return [self._stored(r) for r in await self._docs.query(customer_id, domain_id, query)]


class AttestationStore:
    """Obligations. There is no delete, and sealed records cannot be replaced."""

    def __init__(self, documents: AttestationDocuments) -> None:
        self._docs = documents

    @staticmethod
    def _document(obligation: Obligation) -> dict[str, Any]:
        body = obligation.attestation.model_dump(mode="json")
        body.update(obligation.meta.model_dump(mode="json"))
        body["id"] = obligation.attestation_id
        body["doc_type"] = ATTESTATION_DOC_TYPE
        return body

    @staticmethod
    def _stored(row: Row) -> StoredObligation:
        doc = _body(row[0])
        try:
            meta = ObligationMeta.model_validate(
                {k: v for k, v in doc.items() if k in _META_FIELDS}
            )
            record = Attestation.model_validate(
                {k: v for k, v in doc.items() if k not in _META_FIELDS}
            )
        except ValidationError as exc:
            raise _invalid_record() from exc
        return StoredObligation(Obligation(attestation=record, meta=meta), row[1])

    async def get(
        self, customer_id: str, domain_id: str, attestation_id: str
    ) -> StoredObligation | None:
        row = await self._docs.read(customer_id, domain_id, attestation_id)
        if row is None or row[0].get("doc_type") != ATTESTATION_DOC_TYPE:
            return None
        return self._stored(row)

    async def create(self, obligation: Obligation) -> StoredObligation:
        """Create-only: an existing id is ``attestation_document_exists``."""
        return self._stored(await self._docs.create(self._document(obligation)))

    async def create_if_absent(self, obligation: Obligation) -> tuple[StoredObligation, bool]:
        """Idempotent materialization: ``(stored, created)``. The write is one document, so a
        failed attempt leaves nothing behind that could block a retry."""
        try:
            return await self.create(obligation), True
        except StaleVersionError as exc:
            if exc.reason != DOCUMENT_EXISTS:
                raise
        existing = await self.get(
            obligation.attestation.customer_id.root,
            obligation.domain_id,
            obligation.attestation_id,
        )
        if existing is None:
            raise stale(DOCUMENT_MODIFIED)
        return existing, False

    async def replace(self, obligation: Obligation, *, if_match: str) -> StoredObligation:
        current = await self.get(
            obligation.attestation.customer_id.root,
            obligation.domain_id,
            obligation.attestation_id,
        )
        if current is None or current.etag != if_match:
            if current is not None and is_sealed(current.obligation):
                raise stale(ATTESTATION_SEALED, "an attested or waived record is sealed")
            raise stale(DOCUMENT_MODIFIED, "the obligation changed")
        check_replace(current.obligation, obligation)
        return self._stored(await self._docs.replace(self._document(obligation), if_match=if_match))

    async def list(
        self,
        customer_id: str,
        domain_id: str,
        *,
        campaign_id: str | None = None,
        status: str | None = None,
        kind: str | None = None,
        subject_id: str | None = None,
        person_id: str | None = None,
        curator_attests: bool | None = None,
        limit: int = 50,
        after_id: str | None = None,
        newest_attested: bool = False,
    ) -> list[StoredObligation]:
        equals: dict[str, str | int | bool] = {}
        for name, value in (
            ("campaign_id", campaign_id),
            ("status", status),
            ("attestation_kind", kind),
            ("subject_id", subject_id),
        ):
            if value is not None:
                equals[name] = value
        if curator_attests is not None:
            equals["curator_attests"] = curator_attests
        query = DocQuery(
            doc_type=ATTESTATION_DOC_TYPE,
            equals=equals,
            contains=None if person_id is None else ("owner_person_ids", person_id),
            order_by="attested_at" if newest_attested else "id",
            descending=newest_attested,
            limit=limit,
            after_id=None if newest_attested else after_id,
        )
        return [self._stored(r) for r in await self._docs.query(customer_id, domain_id, query)]

    async def latest_attested(
        self, customer_id: str, domain_id: str, subject_id: str, kind: str
    ) -> StoredObligation | None:
        found = await self.list(
            customer_id,
            domain_id,
            status="attested",
            kind=kind,
            subject_id=subject_id,
            limit=1,
            newest_attested=True,
        )
        return found[0] if found else None

    async def corrections_of(
        self, customer_id: str, domain_id: str, original_id: str
    ) -> list[StoredObligation]:
        rows = await self._docs.query(
            customer_id,
            domain_id,
            DocQuery(doc_type=ATTESTATION_DOC_TYPE, equals={"corrects": original_id}, limit=200),
        )
        return [self._stored(r) for r in rows]


@dataclass(frozen=True, slots=True)
class AttestationStores:
    campaigns: CampaignStore
    attestations: AttestationStore


def in_memory_attestation_stores() -> AttestationStores:
    return AttestationStores(
        campaigns=CampaignStore(InMemoryAttestationDocuments()),
        attestations=AttestationStore(InMemoryAttestationDocuments()),
    )
