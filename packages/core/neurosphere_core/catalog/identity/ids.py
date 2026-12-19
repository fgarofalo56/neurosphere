"""Deterministic canonical ids of the identity model (PRP-118).

A workload identity's id comes from cloud, customer and EITHER its client id OR its Azure resource
id, never from a display name, so declaring the same identity twice reuses one entity. Resource
ids compare by normalised path segments (lowercase, no empty segments), never by substring.
"""

from __future__ import annotations

import hashlib
import re
from typing import Final

__all__ = [
    "EDGE_SLUG",
    "IDENTITY_SOURCE_SEGMENT",
    "edge_id_from_slug",
    "entitled_to_edge_id",
    "entitled_to_edge_slug",
    "entitlement_key",
    "normalise_client_id",
    "normalise_resource_id",
    "resource_segments",
    "resource_within",
    "runs_as_edge_id",
    "workload_identity_id",
]

#: Same grammar as ``catalog.protocol.CANONICAL_ID_PATTERN`` (kept here to avoid an import cycle).
CANONICAL_ID_PATTERN: Final = (
    r"^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._/=-]+$"
)
#: Source segment of every workload identity and identity edge id.
IDENTITY_SOURCE_SEGMENT: Final = "entra"
_SLUG: Final = 32
EDGE_SLUG: Final = 24
_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_TOKEN = re.compile(r"^[a-z0-9._-]{1,128}$")
_RESOURCE = re.compile(r"^/subscriptions/[A-Za-z0-9._-]{1,128}(/[A-Za-z0-9._()-]{1,256}){0,40}$")


def _digest(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:_SLUG]


def _check_tenancy(cloud: str, customer: str) -> None:
    if cloud not in ("commercial", "government"):
        raise ValueError("cloud must be commercial or government")
    if not _TOKEN.fullmatch(customer):
        raise ValueError("customer must be a lowercase token")


def normalise_client_id(client_id: str) -> str:
    """The lowercase hyphenated GUID form; anything else is refused."""
    value = client_id.strip().lower()
    if not _GUID.fullmatch(value):
        raise ValueError("client_id must be a hyphenated GUID")
    return value


def resource_segments(resource_id: str) -> tuple[str, ...]:
    """Lowercase, non-empty path segments of an Azure resource id."""
    return tuple(part.lower() for part in resource_id.strip().split("/") if part)


def normalise_resource_id(resource_id: str) -> str:
    """``/``-joined lowercase segments; refuses anything that is not a subscription path."""
    value = resource_id.strip()
    if not _RESOURCE.fullmatch(value):
        raise ValueError("resource_id must be an Azure resource id under /subscriptions/")
    return "/" + "/".join(resource_segments(value))


def resource_within(resource_id: str, scope: str) -> bool:
    """True when ``resource_id`` equals ``scope`` or lies under it, segment by segment."""
    child, parent = resource_segments(resource_id), resource_segments(scope)
    return bool(parent) and child[: len(parent)] == parent


def workload_identity_id(
    cloud: str, customer: str, *, client_id: str | None = None, resource_id: str | None = None
) -> str:
    """Canonical id of a workload identity from its client id or, without one, its resource id.

    The client id wins when both are given, so one identity never gets two ids.
    """
    _check_tenancy(cloud, customer)
    if client_id is not None:
        slug = "c-" + _digest("client", normalise_client_id(client_id))
    elif resource_id is not None:
        slug = "r-" + _digest("resource", normalise_resource_id(resource_id))
    else:
        raise ValueError("a workload identity needs a client_id or a resource_id")
    return f"{cloud}:{customer}:{IDENTITY_SOURCE_SEGMENT}:workload_identity:{slug}"


def runs_as_edge_id(cloud: str, customer: str, source_id: str, identity_id: str) -> str:
    """One ``runs_as`` edge per (subject, identity) pair."""
    _check_tenancy(cloud, customer)
    slug = _digest("runs_as", source_id, identity_id)
    return f"{cloud}:{customer}:{IDENTITY_SOURCE_SEGMENT}:runs_as:{slug}"


def entitlement_key(grant_kind: str, role_or_permission: str, scope_ref: str | None) -> str:
    """Stable key of one entitlement: grant kind, role and scope (scope compared normalised)."""
    scope = "/".join(resource_segments(scope_ref)) if scope_ref else ""
    return f"{grant_kind}|{role_or_permission}|{scope}"


def entitled_to_edge_slug(identity_id: str, target_id: str, key: str) -> str:
    """The 24-hex slug of one entitlement edge (also the projection's ledger entry)."""
    return _digest("entitled_to", identity_id, target_id, key)[:EDGE_SLUG]


def entitled_to_edge_id(
    cloud: str, customer: str, identity_id: str, target_id: str, key: str
) -> str:
    """One ``entitled_to`` edge per (identity, target, entitlement): it carries one entitlement,
    so an entitlement no longer seen ends by ending its edge."""
    _check_tenancy(cloud, customer)
    slug = entitled_to_edge_slug(identity_id, target_id, key)
    return edge_id_from_slug(cloud, customer, slug)


def edge_id_from_slug(cloud: str, customer: str, slug: str) -> str:
    return f"{cloud}:{customer}:{IDENTITY_SOURCE_SEGMENT}:entitled_to:{slug}"
