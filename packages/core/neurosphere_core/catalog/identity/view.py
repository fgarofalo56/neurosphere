"""Subject identity view: run-as identities, their entitlements and collection state (PRP-118).

Read-only and bounded. Everything is read with the caller's ``IdentityScope``: an identity or a
target outside it is left out entirely (not counted, not named). A ``runs_as`` edge a steward
rejected is hidden. An entitlement whose edge was ended (a later complete run no longer saw it)
is shown with its ``valid_to``. An identity that was never collected says so: an empty list
next to ``not_collected`` never means "no access".
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Final, Literal

from neurosphere_contracts.catalog.v1.entitled_to import EntitledToRelation
from neurosphere_contracts.catalog.v1.runs_as import RunsAsRelation
from neurosphere_contracts.catalog.v1.workload_identity import WorkloadIdentity
from pydantic import BaseModel, ConfigDict, Field

from neurosphere_core.catalog.identity.observations import CollectionState
from neurosphere_core.catalog.protocol import CatalogRepository, EdgeFilter
from neurosphere_core.catalog.rules import present_edge
from neurosphere_core.paging import PageRequest
from neurosphere_core.scope import IdentityScope

__all__ = [
    "MAX_ENTITLEMENTS_PER_VIEW_IDENTITY",
    "MAX_IDENTITIES_PER_VIEW",
    "RUN_AS_SUBJECT_TYPES",
    "EntitlementView",
    "IdentityView",
    "SubjectIdentityView",
    "identity_view",
]

#: Entity types that can be the source of a ``runs_as`` edge (contract pattern).
RUN_AS_SUBJECT_TYPES: Final = frozenset({"agent", "agent_version", "tool", "service", "mcp_server"})
MAX_IDENTITIES_PER_VIEW: Final = 20
MAX_ENTITLEMENTS_PER_VIEW_IDENTITY: Final = 200


class EntitlementView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    edge_id: str
    target_id: str
    target_type: str
    target_name: str
    grant_kind: str
    role_or_permission: str
    scope_ref: str | None
    plane: Literal["control", "data"]
    access: Literal["read", "write", "admin"]
    access_reason: str | None
    source: str
    first_observed: str
    last_observed: str
    valid_to: str | None


class IdentityView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    identity_id: str
    display_name: str
    identity_kind: str
    client_id: str | None
    resource_id: str | None
    discovery: str
    runs_as_edge_id: str
    runs_as_status: str
    collection: CollectionState
    collection_reason: str | None
    collected_at: str | None
    planes: list[str]
    unmatched_targets: int | None
    entitlements: list[EntitlementView]
    entitlements_truncated: bool


class SubjectIdentityView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    subject_id: str
    identities: list[IdentityView] = Field(default_factory=list)
    truncated: bool = False
    domain_ids: list[str] = Field(default_factory=list)


def _root(value: Any) -> Any:
    while hasattr(value, "root"):
        value = value.root
    return value


def _text(value: Any) -> str | None:
    value = _root(value)
    return value if isinstance(value, str) else None


def _type_of(canonical_id: str) -> str:
    parts = canonical_id.split(":", 4)
    return parts[3] if len(parts) == 5 else ""


def _attributes(entity: Any) -> dict[str, Any]:
    raw = _root(getattr(entity, "attributes", None))
    if not isinstance(raw, dict):
        return {}
    return {str(k): _root(v) for k, v in raw.items()}


def _count(value: Any) -> int | None:
    """A non-negative whole count (attribute numbers may come back as floats), else None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return int(value) if value >= 0 and float(value).is_integer() else None


def _collection(attrs: dict[str, Any]) -> CollectionState:
    state = attrs.get("entitlement_collection")
    if state in ("collected", "partial", "failed"):
        return state
    return "not_collected"


def _name(entity: Any) -> str:
    for field in ("display_name", "name", "model_name", "deployment_name"):
        value = _text(getattr(entity, field, None))
        if value:
            return value
    return _text(entity.id) or ""


async def _entitlements(
    repo: CatalogRepository, scope: IdentityScope, identity_id: str
) -> tuple[list[EntitlementView], bool]:
    page = await repo.list_edges_by_node(
        scope,
        identity_id,
        "out",
        EdgeFilter(relation_types=["entitled_to"]),
        PageRequest(page_size=MAX_ENTITLEMENTS_PER_VIEW_IDENTITY),
    )
    rows: list[EntitlementView] = []
    targets: dict[str, Any] = {}
    for edge in page.items:
        if not isinstance(edge, EntitledToRelation):
            continue
        target_id = _text(edge.target_id) or ""
        if target_id not in targets:
            targets[target_id] = await repo.get_entity(scope, target_id)
        target = targets[target_id]
        if target is None:
            continue  # out of scope or gone: hidden entirely
        edge_end = _text(edge.validity.valid_to)
        for ent in edge.entitlements:
            rows.append(
                EntitlementView(
                    edge_id=_text(edge.id) or "",
                    target_id=target_id,
                    target_type=_type_of(target_id),
                    target_name=_name(target),
                    grant_kind=str(ent.grant_kind),
                    role_or_permission=_text(ent.role_or_permission) or "",
                    scope_ref=_text(ent.scope_ref),
                    plane=ent.plane,
                    access=ent.access,
                    access_reason=_text(ent.access_reason),
                    source=str(ent.source),
                    first_observed=_text(ent.first_observed) or "",
                    last_observed=_text(ent.last_observed) or "",
                    valid_to=_text(ent.valid_to) or edge_end,
                )
            )
    return rows, page.next_cursor is not None


async def identity_view(
    repo: CatalogRepository, scope: IdentityScope, entity_id: str, *, now: datetime
) -> SubjectIdentityView | None:
    """The view of ``entity_id``, or None when it is missing, out of scope or not a run-as
    subject type (the same answer for each)."""
    if _type_of(entity_id) not in RUN_AS_SUBJECT_TYPES:
        return None
    subject = await repo.get_entity(scope, entity_id)
    if subject is None:
        return None
    domains: set[str] = set()
    subject_domain = _text(getattr(subject, "domain_id", None))
    if subject_domain:
        domains.add(subject_domain)
    page = await repo.list_edges_by_node(
        scope,
        entity_id,
        "out",
        EdgeFilter(relation_types=["runs_as"]),
        PageRequest(page_size=MAX_IDENTITIES_PER_VIEW),
    )
    edges = [e for e in page.items if isinstance(e, RunsAsRelation)]
    overrides = await repo.list_overrides_for_edges(scope, [_text(e.id) or "" for e in edges])
    identities: list[IdentityView] = []
    for edge in edges:
        edge_id = _text(edge.id) or ""
        presented = present_edge(edge, overrides.get(edge_id, ()), now)
        if presented.hidden:
            continue
        identity = await repo.get_entity(scope, _text(edge.target_id) or "")
        if not isinstance(identity, WorkloadIdentity):
            continue  # out of scope or missing: hidden entirely
        attrs = _attributes(identity)
        rows, truncated = await _entitlements(repo, scope, identity.id)
        identity_domain = _text(identity.domain_id)
        if identity_domain:
            domains.add(identity_domain)
        unmatched = attrs.get("unmatched_targets")
        planes = attrs.get("entitlement_planes")
        identities.append(
            IdentityView(
                identity_id=identity.id,
                display_name=_text(identity.display_name) or identity.id,
                identity_kind=str(identity.identity_kind),
                client_id=_text(identity.client_id),
                resource_id=_text(identity.resource_id),
                discovery=str(identity.discovery),
                runs_as_edge_id=edge_id,
                runs_as_status=str(presented.status),
                collection=_collection(attrs),
                collection_reason=_text(attrs.get("entitlement_reason")),
                collected_at=_text(attrs.get("entitlement_collected_at")),
                planes=[p for p in planes.split(",") if p] if isinstance(planes, str) else [],
                unmatched_targets=_count(unmatched),
                entitlements=rows,
                entitlements_truncated=truncated,
            )
        )
    return SubjectIdentityView(
        subject_id=entity_id,
        identities=identities,
        truncated=page.next_cursor is not None,
        domain_ids=sorted(domains),
    )
