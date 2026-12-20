"""Incident and alert-rule stores (PRP-132 item 1): one document port, two typed stores.

:class:`IncidentDocuments` is the container-level port: create-only insert, ETag-conditional
replace, point read, a bounded query inside one ``/customer_id`` + ``/domain_id`` partition and a
bounded customer-wide query (rules only: at most 200 per customer). It has an in-memory twin here
and a Cosmos implementation in :mod:`.cosmos_store`, over the containers PRP-127 declared:

* ``alert_rules``: :class:`AlertRuleStore`. Rule documents (id = ``alert_rule_id``), the per-rule
  evaluation state (``state:<rule id>``: the last summary word per control, for the control
  source) and one customer-wide name claim per rule (``claim:<rule id>`` in the rule's domain
  partition is not enough to keep ids unique across domains, so the claim lives in the
  customer's control-domain partition).
* ``incidents``: :class:`IncidentStore`. Incidents (id = ``incident_id``), the (rule, subject)
  groups (``group:<key>``) and the timeline entries (``<incident_id>:<suffix>``); ``doc_type``
  tells them apart.

Store-only fields (``id``, ``doc_type`` and the evaluator's bookkeeping) are stripped before
contract validation. A stored document that fails validation is reported as
``incident_record_invalid`` and never served.
"""

from __future__ import annotations

import copy
import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Protocol, runtime_checkable

from pydantic import ValidationError

from neurosphere_core.errors import DependencyTransientError, StaleVersionError
from neurosphere_core.incidents.models import (
    DOCUMENT_EXISTS,
    DOCUMENT_MODIFIED,
    ENTRY_DOC_TYPE,
    GROUP_DOC_TYPE,
    INCIDENT_DOC_TYPE,
    INCIDENT_RECORD_INVALID,
    RULE_CLAIM_DOC_TYPE,
    RULE_DOC_TYPE,
    RULE_STATE_DOC_TYPE,
    AlertRule,
    Incident,
    IncidentTimelineEntry,
    StoredEntry,
    StoredGroup,
    StoredIncident,
    StoredRule,
)

__all__ = [
    "MAX_QUERY_LIMIT",
    "AlertRuleStore",
    "DocQuery",
    "InMemoryIncidentDocuments",
    "IncidentDocuments",
    "IncidentStore",
    "IncidentStores",
    "in_memory_incident_stores",
    "incident_stores_over",
]

MAX_QUERY_LIMIT: Final = 500
MAX_SEEN_KEYS: Final = 200
_INCIDENT_STORE_ONLY: Final = frozenset(
    {"id", "doc_type", "opened_notified", "signal_state", "seen_keys", "source"}
)
_STORE_ONLY: Final = frozenset({"id", "doc_type"})

Row = tuple[dict[str, Any], str]
"""A stored document and its ETag."""


@dataclass(frozen=True, slots=True)
class DocQuery:
    """A bounded query. Field names are fixed by the stores, never request input."""

    doc_type: str
    equals: Mapping[str, str | int | bool] | None = None
    one_of: tuple[str, tuple[str, ...]] | None = None
    """``(field, values)``: rows whose field is one of ``values``."""
    contains: tuple[str, str] | None = None
    """``(array field, value)``: rows whose array field holds ``value``."""
    order_by: str = "id"
    descending: bool = False
    limit: int = 50


@runtime_checkable
class IncidentDocuments(Protocol):
    """One container. Errors: ``StaleVersionError`` (:data:`DOCUMENT_EXISTS` /
    :data:`DOCUMENT_MODIFIED`); outages are ``DependencyTransientError``."""

    async def read(self, customer_id: str, domain_id: str, doc_id: str) -> Row | None: ...

    async def create(self, document: Mapping[str, Any]) -> Row: ...

    async def replace(self, document: Mapping[str, Any], *, if_match: str) -> Row: ...

    async def query(self, customer_id: str, domain_id: str, query: DocQuery) -> list[Row]: ...

    async def query_customer(self, customer_id: str, query: DocQuery) -> list[Row]:
        """Every partition of one customer (bounded; used for rules only)."""
        ...


def _sort_key(row: Mapping[str, Any], name: str) -> tuple[str, str]:
    value = row.get(name)
    text = f"{value:020d}" if isinstance(value, int) else str(value or "")
    return (text, str(row.get("id", "")))


def _matches(doc: Mapping[str, Any], query: DocQuery) -> bool:
    if doc.get("doc_type") != query.doc_type:
        return False
    for name, value in (query.equals or {}).items():
        if doc.get(name) != value:
            return False
    if query.one_of is not None:
        name, values = query.one_of
        if doc.get(name) not in values:
            return False
    if query.contains is not None:
        name, value = query.contains
        held = doc.get(name)
        if not isinstance(held, list) or value not in held:
            return False
    return True


class InMemoryIncidentDocuments:
    """Process-local :class:`IncidentDocuments` (``NS_ENV=local`` and tests only)."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, str], Row] = {}
        self._etags = itertools.count(1)

    def _etag(self) -> str:
        return f'"mem-{next(self._etags)}"'

    @staticmethod
    def _key(document: Mapping[str, Any]) -> tuple[str, str, str]:
        return (str(document["customer_id"]), str(document["domain_id"]), str(document["id"]))

    async def read(self, customer_id: str, domain_id: str, doc_id: str) -> Row | None:
        row = self._rows.get((customer_id, domain_id, doc_id))
        return None if row is None else (copy.deepcopy(row[0]), row[1])

    async def create(self, document: Mapping[str, Any]) -> Row:
        key = self._key(document)
        if key in self._rows:
            raise StaleVersionError("the document exists", reason=DOCUMENT_EXISTS)
        row = (copy.deepcopy(dict(document)), self._etag())
        self._rows[key] = row
        return copy.deepcopy(row[0]), row[1]

    async def replace(self, document: Mapping[str, Any], *, if_match: str) -> Row:
        key = self._key(document)
        current = self._rows.get(key)
        if current is None or current[1] != if_match:
            raise StaleVersionError("the document changed", reason=DOCUMENT_MODIFIED)
        row = (copy.deepcopy(dict(document)), self._etag())
        self._rows[key] = row
        return copy.deepcopy(row[0]), row[1]

    def _select(self, rows: Sequence[Row], query: DocQuery) -> list[Row]:
        found = [r for r in rows if _matches(r[0], query)]
        found.sort(key=lambda r: _sort_key(r[0], query.order_by), reverse=query.descending)
        limit = max(1, min(query.limit, MAX_QUERY_LIMIT))
        return [(copy.deepcopy(d), e) for d, e in found[:limit]]

    async def query(self, customer_id: str, domain_id: str, query: DocQuery) -> list[Row]:
        rows = [
            row
            for (customer, domain, _), row in self._rows.items()
            if customer == customer_id and domain == domain_id
        ]
        return self._select(rows, query)

    async def query_customer(self, customer_id: str, query: DocQuery) -> list[Row]:
        rows = [row for (customer, _, _), row in self._rows.items() if customer == customer_id]
        return self._select(rows, query)


def _invalid() -> DependencyTransientError:
    return DependencyTransientError(
        "a stored incident record failed validation",
        reason=INCIDENT_RECORD_INVALID,
        upstream_invalid=True,
    )


def _strip(doc: Mapping[str, Any], drop: frozenset[str]) -> dict[str, Any]:
    return {k: v for k, v in doc.items() if k not in drop}


def rule_from_row(row: Row) -> StoredRule:
    doc, etag = row
    try:
        return StoredRule(AlertRule.model_validate(_strip(doc, _STORE_ONLY)), etag)
    except ValidationError:
        raise _invalid() from None


def incident_from_row(row: Row) -> StoredIncident:
    doc, etag = row
    try:
        incident = Incident.model_validate(_strip(doc, _INCIDENT_STORE_ONLY))
    except ValidationError:
        raise _invalid() from None
    seen = doc.get("seen_keys")
    return StoredIncident(
        incident=incident,
        etag=etag,
        opened_notified=bool(doc.get("opened_notified", True)),
        signal_state=str(doc.get("signal_state") or "reporting"),
        seen_keys=tuple(str(k) for k in seen) if isinstance(seen, list) else (),
        source=doc.get("source") if isinstance(doc.get("source"), str) else None,
    )


def entry_from_row(row: Row) -> StoredEntry:
    doc, etag = row
    try:
        return StoredEntry(IncidentTimelineEntry.model_validate(_strip(doc, _STORE_ONLY)), etag)
    except ValidationError:
        raise _invalid() from None


def _group_from_row(row: Row) -> StoredGroup:
    doc, etag = row
    return StoredGroup(
        key=str(doc["key"]),
        customer_id=str(doc["customer_id"]),
        domain_id=str(doc["domain_id"]),
        alert_rule_id=str(doc["alert_rule_id"]),
        subject_id=doc.get("subject_id") if isinstance(doc.get("subject_id"), str) else None,
        sequence=int(doc["sequence"]),
        incident_id=str(doc["incident_id"]),
        etag=etag,
    )


class AlertRuleStore:
    """Rules, their evaluation state and their customer-wide id claims (``alert_rules``)."""

    def __init__(self, documents: IncidentDocuments) -> None:
        self._docs = documents

    @property
    def documents(self) -> IncidentDocuments:
        return self._docs

    async def get(self, customer_id: str, domain_id: str, alert_rule_id: str) -> StoredRule | None:
        row = await self._docs.read(customer_id, domain_id, alert_rule_id)
        if row is None or row[0].get("doc_type") != RULE_DOC_TYPE:
            return None
        return rule_from_row(row)

    async def list_raw(self, customer_id: str, *, limit: int = 250) -> list[Row]:
        """Every rule document of the customer, unvalidated (the evaluator skips bad ones)."""
        return await self._docs.query_customer(
            customer_id, DocQuery(RULE_DOC_TYPE, order_by="alert_rule_id", limit=limit)
        )

    async def list_rules(self, customer_id: str, *, limit: int = 250) -> list[StoredRule]:
        return [rule_from_row(r) for r in await self.list_raw(customer_id, limit=limit)]

    async def count_rules(self, customer_id: str) -> int:
        """Rule documents of the customer (a claim left behind by a failed create is not a
        rule: it does not count toward the cap, and a retry of that create reuses it)."""
        rows = await self._docs.query_customer(
            customer_id, DocQuery(RULE_DOC_TYPE, limit=MAX_QUERY_LIMIT)
        )
        return len(rows)

    async def claimed_domain(
        self, customer_id: str, claim_domain_id: str, alert_rule_id: str
    ) -> str | None:
        """The rule domain the claim of ``alert_rule_id`` names (point read), or ``None``."""
        row = await self._docs.read(customer_id, claim_domain_id, f"claim:{alert_rule_id}")
        if row is None or row[0].get("doc_type") != RULE_CLAIM_DOC_TYPE:
            return None
        domain = row[0].get("rule_domain_id")
        return domain if isinstance(domain, str) else None

    async def find_claim(self, customer_id: str, alert_rule_id: str) -> str | None:
        """The domain of the rule ``alert_rule_id`` claims, or ``None``."""
        rows = await self._docs.query_customer(
            customer_id,
            DocQuery(RULE_CLAIM_DOC_TYPE, equals={"alert_rule_id": alert_rule_id}, limit=1),
        )
        if not rows:
            return None
        domain = rows[0][0].get("rule_domain_id")
        return domain if isinstance(domain, str) else None

    async def claim(
        self, customer_id: str, claim_domain_id: str, alert_rule_id: str, rule_domain_id: str
    ) -> None:
        """Create-only claim of ``alert_rule_id`` (``DOCUMENT_EXISTS`` when taken)."""
        await self._docs.create(
            {
                "id": f"claim:{alert_rule_id}",
                "doc_type": RULE_CLAIM_DOC_TYPE,
                "customer_id": customer_id,
                "domain_id": claim_domain_id,
                "alert_rule_id": alert_rule_id,
                "rule_domain_id": rule_domain_id,
            }
        )

    async def create(self, rule: AlertRule) -> StoredRule:
        doc = rule.model_dump(mode="json")
        doc.update(id=rule.alert_rule_id.root, doc_type=RULE_DOC_TYPE)
        return rule_from_row(await self._docs.create(doc))

    async def replace(self, rule: AlertRule, *, if_match: str) -> StoredRule:
        doc = rule.model_dump(mode="json")
        doc.update(id=rule.alert_rule_id.root, doc_type=RULE_DOC_TYPE)
        return rule_from_row(await self._docs.replace(doc, if_match=if_match))

    async def get_state(
        self, customer_id: str, domain_id: str, alert_rule_id: str
    ) -> tuple[dict[str, Any], str | None]:
        row = await self._docs.read(customer_id, domain_id, f"state:{alert_rule_id}")
        if row is None:
            return {}, None
        state = row[0].get("state")
        return (dict(state) if isinstance(state, dict) else {}), row[1]

    async def put_state(
        self,
        customer_id: str,
        domain_id: str,
        alert_rule_id: str,
        state: Mapping[str, Any],
        *,
        if_match: str | None,
    ) -> None:
        """Create the state document, or replace it under ``if_match`` (stale -> raises)."""
        doc = {
            "id": f"state:{alert_rule_id}",
            "doc_type": RULE_STATE_DOC_TYPE,
            "customer_id": customer_id,
            "domain_id": domain_id,
            "alert_rule_id": alert_rule_id,
            "state": dict(state),
        }
        if if_match is None:
            await self._docs.create(doc)
        else:
            await self._docs.replace(doc, if_match=if_match)


def _incident_doc(
    incident: Incident,
    *,
    opened_notified: bool,
    signal_state: str,
    seen_keys: Sequence[str],
    source: str | None,
) -> dict[str, Any]:
    doc = incident.model_dump(mode="json")
    doc.update(
        id=incident.incident_id.root,
        doc_type=INCIDENT_DOC_TYPE,
        opened_notified=opened_notified,
        signal_state=signal_state,
        seen_keys=list(seen_keys)[-MAX_SEEN_KEYS:],
        source=source,
    )
    return doc


class IncidentStore:
    """Incidents, groups and timeline entries (``incidents``)."""

    def __init__(self, documents: IncidentDocuments) -> None:
        self._docs = documents

    @property
    def documents(self) -> IncidentDocuments:
        return self._docs

    # -- incidents ------------------------------------------------------------------------

    async def get(
        self, customer_id: str, domain_id: str, incident_id: str
    ) -> StoredIncident | None:
        row = await self._docs.read(customer_id, domain_id, incident_id)
        if row is None or row[0].get("doc_type") != INCIDENT_DOC_TYPE:
            return None
        return incident_from_row(row)

    async def create(
        self,
        incident: Incident,
        *,
        opened_notified: bool = False,
        seen_keys: Sequence[str] = (),
        source: str | None = None,
    ) -> StoredIncident:
        doc = _incident_doc(
            incident,
            opened_notified=opened_notified,
            signal_state="reporting",
            seen_keys=seen_keys,
            source=source,
        )
        return incident_from_row(await self._docs.create(doc))

    async def replace(
        self,
        stored: StoredIncident,
        incident: Incident,
        *,
        if_match: str,
        opened_notified: bool | None = None,
        signal_state: str | None = None,
        seen_keys: Sequence[str] | None = None,
    ) -> StoredIncident:
        doc = _incident_doc(
            incident,
            opened_notified=stored.opened_notified if opened_notified is None else opened_notified,
            signal_state=stored.signal_state if signal_state is None else signal_state,
            seen_keys=stored.seen_keys if seen_keys is None else seen_keys,
            source=stored.source,
        )
        return incident_from_row(await self._docs.replace(doc, if_match=if_match))

    async def list_incidents(
        self,
        customer_id: str,
        domain_id: str,
        *,
        statuses: tuple[str, ...] | None = None,
        severity: str | None = None,
        alert_rule_id: str | None = None,
        entity_id: str | None = None,
        source: str | None = None,
        limit: int = 100,
    ) -> list[StoredIncident]:
        """Newest first (``opened_at``), inside one domain partition."""
        equals: dict[str, str | int | bool] = {}
        if severity is not None:
            equals["severity"] = severity
        if source is not None:
            equals["source"] = source
        if alert_rule_id is not None:
            equals["alert_rule_id"] = alert_rule_id
        rows = await self._docs.query(
            customer_id,
            domain_id,
            DocQuery(
                INCIDENT_DOC_TYPE,
                equals=equals or None,
                one_of=("status", statuses) if statuses else None,
                contains=("affected_entity_ids", entity_id) if entity_id else None,
                order_by="opened_at",
                descending=True,
                limit=limit,
            ),
        )
        return [incident_from_row(r) for r in rows]

    # -- groups ---------------------------------------------------------------------------

    async def get_group(self, customer_id: str, domain_id: str, key: str) -> StoredGroup | None:
        row = await self._docs.read(customer_id, domain_id, f"group:{key}")
        if row is None or row[0].get("doc_type") != GROUP_DOC_TYPE:
            return None
        return _group_from_row(row)

    @staticmethod
    def _group_doc(
        customer_id: str,
        domain_id: str,
        key: str,
        alert_rule_id: str,
        subject_id: str | None,
        sequence: int,
        incident_id: str,
    ) -> dict[str, Any]:
        return {
            "id": f"group:{key}",
            "doc_type": GROUP_DOC_TYPE,
            "customer_id": customer_id,
            "domain_id": domain_id,
            "key": key,
            "alert_rule_id": alert_rule_id,
            "subject_id": subject_id,
            "sequence": sequence,
            "incident_id": incident_id,
        }

    async def create_group(
        self,
        customer_id: str,
        domain_id: str,
        key: str,
        alert_rule_id: str,
        subject_id: str | None,
        incident_id: str,
    ) -> StoredGroup:
        doc = self._group_doc(
            customer_id, domain_id, key, alert_rule_id, subject_id, 1, incident_id
        )
        return _group_from_row(await self._docs.create(doc))

    async def advance_group(self, group: StoredGroup, incident_id: str) -> StoredGroup:
        """Point the group at its next incident (``DOCUMENT_MODIFIED`` when another won)."""
        doc = self._group_doc(
            group.customer_id,
            group.domain_id,
            group.key,
            group.alert_rule_id,
            group.subject_id,
            group.sequence + 1,
            incident_id,
        )
        return _group_from_row(await self._docs.replace(doc, if_match=group.etag))

    async def touch_group(self, group: StoredGroup) -> StoredGroup:
        """Rewrite the group unchanged under its ETag (a new ETag; ``DOCUMENT_MODIFIED`` when
        it moved). A reopen uses it so a concurrent :meth:`advance_group` cannot also win."""
        doc = self._group_doc(
            group.customer_id,
            group.domain_id,
            group.key,
            group.alert_rule_id,
            group.subject_id,
            group.sequence,
            group.incident_id,
        )
        return _group_from_row(await self._docs.replace(doc, if_match=group.etag))

    # -- timeline -------------------------------------------------------------------------

    async def add_entry(self, entry: IncidentTimelineEntry) -> bool:
        """Create-only append. ``False`` when the entry already exists (a retry)."""
        doc = entry.model_dump(mode="json")
        doc.update(id=entry.entry_id.root, doc_type=ENTRY_DOC_TYPE)
        try:
            await self._docs.create(doc)
        except StaleVersionError as exc:
            if exc.reason == DOCUMENT_EXISTS:
                return False
            raise
        return True

    async def put_summary_entry(self, entry: IncidentTimelineEntry) -> None:
        """The one ``signal_repeated`` summary after the 50th repeat: created, then replaced."""
        doc = entry.model_dump(mode="json")
        doc.update(id=entry.entry_id.root, doc_type=ENTRY_DOC_TYPE)
        current = await self._docs.read(
            entry.customer_id.root, entry.domain_id.root, entry.entry_id.root
        )
        if current is None:
            try:
                await self._docs.create(doc)
                return
            except StaleVersionError:
                current = await self._docs.read(
                    entry.customer_id.root, entry.domain_id.root, entry.entry_id.root
                )
                if current is None:
                    raise
        await self._docs.replace(doc, if_match=current[1])

    async def timeline(
        self, customer_id: str, domain_id: str, incident_id: str, *, limit: int = 200
    ) -> list[StoredEntry]:
        rows = await self._docs.query(
            customer_id,
            domain_id,
            DocQuery(
                ENTRY_DOC_TYPE, equals={"incident_id": incident_id}, order_by="at", limit=limit
            ),
        )
        return [entry_from_row(r) for r in rows]


@dataclass(frozen=True, slots=True)
class IncidentStores:
    rules: AlertRuleStore
    incidents: IncidentStore


def incident_stores_over(rules: IncidentDocuments, incidents: IncidentDocuments) -> IncidentStores:
    return IncidentStores(AlertRuleStore(rules), IncidentStore(incidents))


def in_memory_incident_stores() -> IncidentStores:
    return incident_stores_over(InMemoryIncidentDocuments(), InMemoryIncidentDocuments())
