"""Workspace and API key inventory from the Admin API (Claude Console organizations only).

Both lists are read completely (``after_id`` paging) before anything is created; a list cut short
creates nothing. Entries go through the create-only ``InventorySink`` as observed ``draft``
entities: a workspace as a ``service`` (``service_kind=saas``), an API key as a
``workload_identity`` (``identity_kind=other``). Only ids, names, status, type, scope, the creator
and principal references (a user id passes ``pseudonymize``) and the created, expiry and archive
times are sent. ``partial_key_hint`` is never modelled, a name shaped like a key or an email is
replaced by the key id, and every attribute map passes the content guard. Last-used time is not
documented, so it is not sent.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Final

import httpx
from neurosphere_connector.sinks import InventorySink, Pseudonymizer
from neurosphere_connector.vault import SecretValue
from pydantic import ValidationError

from neurosphere_connector_anthropic_claude.client import Budget, get_json
from neurosphere_connector_anthropic_claude.guard import (
    ContentGuardError,
    assert_inventory_safe,
    looks_secret,
)
from neurosphere_connector_anthropic_claude.hosts import API_KEYS_PATH, WORKSPACES_PATH
from neurosphere_connector_anthropic_claude.models import ApiKey, ListPage, Workspace

__all__ = ["MAX_PAGES", "InventoryResult", "collect_inventory", "natural_key"]

MAX_PAGES: Final = 20
PAGE_SIZE: Final = 1000
UNREADABLE: Final = "inventory_unreadable"
TRUNCATED: Final = "inventory_truncated"
REJECTED: Final = "inventory_output_rejected"
_UNSAFE_NAME: Final = re.compile(r"@|://|[\u0000-\u001f\u007f]")


@dataclass(slots=True)
class InventoryResult:
    reason: str | None = None
    workspaces: int = 0
    keys: int = 0
    created: int = 0


def natural_key(vendor_id: str) -> str:
    """A catalog id segment for a vendor id: lowercase and unique (vendor ids are mixed case)."""
    digest = hashlib.sha256(vendor_id.encode("utf-8")).hexdigest()[:10]
    safe = re.sub(r"[^a-z0-9.-]", "-", vendor_id.lower())[:80]
    return f"{safe}.{digest}"


async def _list(
    http: httpx.AsyncClient,
    key: SecretValue,
    budget: Budget,
    path: str,
    base: list[tuple[str, str]],
) -> tuple[str | None, list[dict[str, Any]]]:
    """(reason, raw items) of a complete paged read; items are parsed by the caller."""
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(MAX_PAGES):
        params = [*base, ("limit", str(PAGE_SIZE))]
        if cursor is not None:
            params.append(("after_id", cursor))
        reply = await get_json(http, path, params, budget, key)
        if not reply.ok or reply.document is None:
            return reply.reason, []
        try:
            page = ListPage.model_validate(reply.document)
        except ValidationError:
            return UNREADABLE, []
        items.extend(page.data)
        if not page.has_more:
            return None, items
        if not page.last_id:
            return UNREADABLE, []
        cursor = page.last_id
    return TRUNCATED, []


def _name(raw: str, fallback: str) -> str:
    return fallback if _UNSAFE_NAME.search(raw) or looks_secret(raw) else raw.strip() or fallback


def _ref(kind: str | None, ident: str | None, pseudonymize: Pseudonymizer) -> str | None:
    """A user id is pseudonymized; a service account id is kept (not a person)."""
    if ident is None:
        return None
    if kind in ("user", "user_actor"):
        return pseudonymize(ident)
    return ident if kind in ("service_account", "service_account_actor") else None


def workspace_attributes(ws: Workspace) -> dict[str, Any]:
    residency = ws.data_residency
    return {
        "display_name": _name(ws.name, f"Workspace {ws.id}"),
        "service_kind": "saas",
        "source_id": "anthropic",
        "vendor_id": ws.id,
        "vendor_object": "workspace",
        "created_at_vendor": ws.created_at,
        "archived_at_vendor": ws.archived_at,
        "workspace_geo": residency.workspace_geo if residency is not None else None,
    }


def key_attributes(
    api_key: ApiKey, connector_id: str, pseudonymize: Pseudonymizer
) -> dict[str, Any]:
    creator, principal, scope = api_key.created_by, api_key.principal, api_key.scope
    principal_id = None
    if principal is not None:
        principal_id = principal.user_id or principal.service_account_id
    # A key of a person often carries their name ("jane-laptop"): only the key id is shown, also
    # when the vendor does not say whose key it is.
    owner = principal if principal is not None else creator
    personal = owner is None or owner.type in ("user", "user_actor")
    fallback = f"API key {api_key.id}"
    return {
        "display_name": fallback if personal else _name(api_key.name, fallback),
        "identity_kind": "other",
        "discovery": "discovered",
        "source_connector_id": connector_id,
        "vendor_id": api_key.id,
        "vendor_object": "api_key",
        "key_type": api_key.key_type,
        "status": api_key.status,
        "scope_type": scope.type if scope is not None else None,
        "workspace_vendor_id": scope.workspace_id if scope is not None else None,
        "created_at_vendor": api_key.created_at,
        "expires_at_vendor": api_key.expires_at,
        "created_by_type": creator.type if creator is not None else None,
        "created_by_ref": _ref(
            creator.type if creator else None, creator.id if creator else None, pseudonymize
        ),
        "principal_type": principal.type if principal is not None else None,
        "principal_ref": _ref(principal.type if principal else None, principal_id, pseudonymize),
    }


async def collect_inventory(
    http: httpx.AsyncClient,
    key: SecretValue,
    budget: Budget,
    sink: InventorySink,
    pseudonymize: Pseudonymizer,
    connector_id: str,
) -> InventoryResult:
    reason, raw_workspaces = await _list(
        http, key, budget, WORKSPACES_PATH, [("include_default", "true")]
    )
    if reason is not None:
        return InventoryResult(reason=reason)
    reason, raw_keys = await _list(http, key, budget, API_KEYS_PATH, [])
    if reason is not None:
        return InventoryResult(reason=reason)
    try:
        workspaces = [Workspace.model_validate(raw) for raw in raw_workspaces]
        keys = [ApiKey.model_validate(raw) for raw in raw_keys]
    except ValidationError:
        return InventoryResult(reason=UNREADABLE)
    entries: list[tuple[str, str, dict[str, Any]]] = []
    try:
        for ws in workspaces:
            attrs = workspace_attributes(ws)
            assert_inventory_safe(attrs)
            entries.append(("service", natural_key(ws.id), attrs))
        for api_key in keys:
            attrs = key_attributes(api_key, connector_id, pseudonymize)
            assert_inventory_safe(attrs)
            entries.append(("workload_identity", natural_key(api_key.id), attrs))
    except ContentGuardError:
        return InventoryResult(reason=REJECTED)
    out = InventoryResult(workspaces=len(workspaces), keys=len(keys))
    for kind, natural, attrs in entries:
        created = await sink.create(entity_kind=kind, natural_key=natural, attributes=attrs)
        out.created += created
    return out
