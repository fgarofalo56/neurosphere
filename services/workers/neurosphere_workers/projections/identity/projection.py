"""Identity projection (PRP-118 item 4): run-as targets in, ``entitled_to`` edges out.

``IdentityProjection`` implements both core ports for one run of one ``entra_identity`` config:

* ``targets()``: the ``workload_identity`` entities in the config's domains (the runner's scoped
  read view), least recently tried first, at most ``MAX_TARGETS_PER_RUN``. Workload
  identities are created only with a ``runs_as`` edge (the run-as route), so these are the run-as
  identities in scope; nothing tenant-wide is read.
* ``record(observation)``: maps each observed entitlement to the in-scope catalog entities it
  applies to and upserts one ``entitled_to`` edge per (identity, target, entitlement) through the
  runner's guarded edge sink. A role assignment at a subscription or resource group applies to
  every catalog entity whose resource reference equals or lies under that scope (segment
  comparison, bounded: ``scope_expansion_truncated``). An assignment that matches no catalog
  entity is counted under ``unmatched_targets`` and never creates an entity. Edges this
  projection wrote before that a COMPLETE read of their grant kind no longer sees are ended
  (``validity.valid_to``); a truncated, failed or not-collected read ends nothing. The identity's
  collection state goes to its scalar ``attributes`` through the guarded field sink.

Every write goes through the runner sinks (tenancy checked, lease fenced, audited, governed:
``runs_as`` edges a steward declared, curated or locked are never changed). No run-as edge is
proposed from discovery: the verification file found no documented field for it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Final

from neurosphere_connector import BindingEnvironment
from neurosphere_contracts.catalog.v1.workload_identity import WorkloadIdentity
from neurosphere_core.catalog.identity import (
    MAX_TARGETS_PER_RUN,
    EntitlementObservation,
    IdentityObservation,
    IdentityTarget,
    RoleAccessMap,
    entitlement_key,
    resource_within,
    to_entitlement,
)
from neurosphere_core.catalog.identity.ids import edge_id_from_slug, entitled_to_edge_slug
from neurosphere_core.catalog.rules import format_timestamp

from neurosphere_workers.projections.identity.ledger import (
    LEDGER_CAPACITY,
    LedgerEntry,
    decode_ledger,
    encode_ledger,
)

__all__ = [
    "CANDIDATES_PER_TYPE",
    "CANDIDATES_TRUNCATED",
    "MAX_TARGETS_PER_ENTITLEMENT",
    "TARGET_TYPES",
    "IdentityProjection",
]

#: Entity types an ``entitled_to`` edge may point at (contract pattern).
TARGET_TYPES: Final = ("grounding_source", "service", "model_deployment", "mcp_server")
#: Catalog entities one scope-level assignment may expand to before it is truncated.
MAX_TARGETS_PER_ENTITLEMENT: Final = 50
#: Catalog entities read per target type when matching grants; a type that returns this many
#: may have more, so a grant that misses can be past the cut (``candidates_truncated``).
CANDIDATES_PER_TYPE: Final = 500
SCOPE_TRUNCATED: Final = "scope_expansion_truncated"
CANDIDATES_TRUNCATED: Final = "candidates_truncated"
LEDGER_FULL: Final = "entitlements_truncated"


def _root(value: Any) -> Any:
    while hasattr(value, "root"):
        value = value.root
    return value


def _attrs(entity: Any) -> dict[str, Any]:
    raw = _root(getattr(entity, "attributes", None))
    return {str(k): _root(v) for k, v in raw.items()} if isinstance(raw, dict) else {}


def _resource_ref(entity: Any) -> str | None:
    """``resource_ref`` (grounding sources) or ``attributes.resource_ref`` (any target type)."""
    value = _root(getattr(entity, "resource_ref", None)) or _attrs(entity).get("resource_ref")
    return value if isinstance(value, str) and value.startswith("/") else None


def _object_id(entity: Any) -> str | None:
    value = _attrs(entity).get("entra_object_id")
    return value.lower() if isinstance(value, str) and value else None


class IdentityProjection:
    """Both identity ports for one run; built per run by the binding."""

    def __init__(self, env: BindingEnvironment, role_map: RoleAccessMap | None = None) -> None:
        self._env = env
        self._roles = role_map or RoleAccessMap.load()
        self._candidates: list[tuple[str, str | None, str | None]] | None = None
        self._candidates_cut = False

    # -- IdentityTargetSource ------------------------------------------------------------

    async def targets(self) -> Sequence[IdentityTarget]:
        found = await self._env.catalog.list_entities(entity_type="workload_identity", limit=500)
        # Least recently tried first (``entitlement_checked_at`` is stamped on every attempt), then
        # least recently collected: an identity that can never be collected (for example
        # ``identity_lookup_unsupported``) moves to the back and cannot starve the rest.
        rows: list[tuple[str, str, IdentityTarget]] = []
        for entity in found:
            if not isinstance(entity, WorkloadIdentity):
                continue
            if _root(entity.lifecycle_status) in ("deprecated", "retired"):
                continue
            stamp = _attrs(entity).get("entitlement_collected_at")
            checked = _attrs(entity).get("entitlement_checked_at")
            rows.append(
                (
                    checked if isinstance(checked, str) else "",
                    stamp if isinstance(stamp, str) else "",
                    IdentityTarget(
                        identity_id=entity.id,
                        identity_kind=str(entity.identity_kind),
                        client_id=_root(entity.client_id),
                        resource_id=_root(entity.resource_id),
                    ),
                )
            )
        rows.sort(key=lambda row: (row[0], row[1], row[2].identity_id))
        return [target for _, _, target in rows[:MAX_TARGETS_PER_RUN]]

    # -- IdentityObservationSink ---------------------------------------------------------

    async def _load_candidates(self) -> list[tuple[str, str | None, str | None]]:
        if self._candidates is None:
            out: list[tuple[str, str | None, str | None]] = []
            for entity_type in TARGET_TYPES:
                found = await self._env.catalog.list_entities(
                    entity_type=entity_type, limit=CANDIDATES_PER_TYPE
                )
                if len(found) >= CANDIDATES_PER_TYPE:
                    self._candidates_cut = True
                out.extend((e.id, _resource_ref(e), _object_id(e)) for e in found)
            self._candidates = out
        return self._candidates

    async def _targets_for(self, obs: EntitlementObservation) -> tuple[list[str], bool]:
        """Catalog entity ids the entitlement applies to, and whether the expansion was cut."""
        if obs.target_ref is None or obs.target_kind == "tenant":
            return [], False
        matched: list[str] = []
        for entity_id, resource, object_id in await self._load_candidates():
            if obs.target_kind == "arm_scope":
                hit = resource is not None and resource_within(resource, obs.target_ref)
            else:
                hit = object_id is not None and object_id == obs.target_ref.lower()
            if hit:
                matched.append(entity_id)
        matched.sort()
        return matched[:MAX_TARGETS_PER_ENTITLEMENT], len(matched) > MAX_TARGETS_PER_ENTITLEMENT

    async def record(self, observation: IdentityObservation) -> None:
        identity = await self._env.catalog.get_entity(observation.identity_id)
        if not isinstance(identity, WorkloadIdentity):
            return  # gone or outside the config's domains: nothing is written
        sinks = self._env.sinks
        if sinks.update_fields is None or sinks.upsert_edges is None:
            return
        now = observation.observed_at
        attrs = _attrs(identity)
        state: dict[str, object] = {
            "entitlement_collection": observation.collection,
            "entitlement_reason": observation.reason,
            "entitlement_checked_at": format_timestamp(now),
        }
        if observation.collection in ("not_collected", "failed"):
            # Nothing was read: no edge changes and the ledger stays as it was.
            await sinks.update_fields.update_fields(
                entity_id=identity.id, fields={"attributes": state}
            )
            return

        old = decode_ledger(attrs)
        new: dict[str, LedgerEntry] = {}
        unmatched = 0
        incomplete: set[str] = set()
        reason = observation.reason
        for obs in observation.entitlements:
            targets, cut = await self._targets_for(obs)
            if cut:
                incomplete.add(obs.grant_kind)
                reason = reason or SCOPE_TRUNCATED
            if self._candidates_cut and obs.target_ref is not None and obs.target_kind != "tenant":
                # The catalog read stopped at the cap: a miss (or a partial expansion) may be
                # an entity past the cut, so nothing of this grant kind is ended this run.
                incomplete.add(obs.grant_kind)
                reason = reason or CANDIDATES_TRUNCATED
            if not targets:
                unmatched += 1
                continue
            for target_id in targets:
                if len(new) >= LEDGER_CAPACITY:
                    incomplete.update(observation.complete_kinds)
                    reason = reason or LEDGER_FULL
                    break
                slug = entitled_to_edge_slug(
                    identity.id,
                    target_id,
                    entitlement_key(obs.grant_kind, obs.role_or_permission, obs.scope_ref),
                )
                if slug in new:
                    continue
                first = old[slug].first_seen if slug in old else now
                await sinks.upsert_edges.upsert(
                    self._edge(identity, slug, target_id, obs, first=first, now=now)
                )
                new[slug] = LedgerEntry(obs.grant_kind, first)

        ended_kinds = set(observation.complete_kinds) - incomplete
        cloud, customer = _root(identity.cloud), _root(identity.customer_id)
        for slug, entry in old.items():
            if slug in new:
                continue
            if entry.grant_kind in ended_kinds:
                await sinks.upsert_edges.end_date(
                    edge_id=edge_id_from_slug(cloud, customer, slug),
                    ended_at=format_timestamp(now),
                )
            elif len(new) < LEDGER_CAPACITY:
                new[slug] = entry  # not read completely this run: kept, not ended

        collection = observation.collection
        if incomplete and collection == "collected":
            collection = "partial"
        state.update(
            {
                "entitlement_collection": collection,
                "entitlement_reason": reason if collection != "collected" else None,
                "entitlement_collected_at": format_timestamp(now),
                "entitlement_planes": ",".join(sorted(observation.surfaces)) or None,
                "unmatched_targets": unmatched,
                "entitlement_edges": len(new),
                **encode_ledger(new),
            }
        )
        await sinks.update_fields.update_fields(entity_id=identity.id, fields={"attributes": state})

    def _edge(
        self,
        identity: WorkloadIdentity,
        slug: str,
        target_id: str,
        obs: EntitlementObservation,
        *,
        first: datetime,
        now: datetime,
    ) -> Mapping[str, object]:
        cloud, customer = _root(identity.cloud), _root(identity.customer_id)
        stamp, first_stamp = format_timestamp(now), format_timestamp(first)
        entitlement = to_entitlement(obs, self._roles, first_observed=first, last_observed=now)
        return {
            "schema_version": "1.0.0",
            "id": edge_id_from_slug(cloud, customer, slug),
            "relation_type": "entitled_to",
            "version": 1,
            "etag": "pending",
            "source_id": identity.id,
            "target_id": target_id,
            "cloud": cloud,
            "customer_id": customer,
            "domain_id": _root(identity.domain_id),
            "provenance": {
                "method": "import",
                "source_id": self._env.config_id,
                "recorded_at": stamp,
            },
            "evidence_ids": [],
            "security_evidence_ids": [],
            "confidence": 1.0,
            "first_observed": first_stamp,
            "last_observed": stamp,
            "validity": {"valid_from": first_stamp, "valid_to": None},
            "status": "asserted",
            "lock": {"locked": False},
            "created_at": stamp,
            "updated_at": stamp,
            "entitlements": [entitlement.model_dump(mode="json")],
        }
