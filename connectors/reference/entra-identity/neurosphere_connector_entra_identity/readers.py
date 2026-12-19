"""Readers for the verified signals (docs/connectors/verification/entra-identity.md).

Each reader reads ONE identity's objects or assignments; none lists users, groups or service
principals of the tenant. Only the fields the verification file names are read, and only values
that pass a strict pattern become observations (anything else is skipped and counted).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

import httpx
from neurosphere_connector.vault import SecretValue
from neurosphere_core.catalog.identity.observations import EntitlementObservation

from neurosphere_connector_entra_identity.client import Budget, ListResult, get_list, get_object

__all__ = [
    "ARM_API_VERSION",
    "GUID",
    "ReadOutcome",
    "lookup_object_id",
    "read_app_role_assignments",
    "read_arm_role_assignments",
    "read_delegated_grants",
    "read_directory_roles",
]

#: Documented on the ARM role assignment list page (retrieved 2026-12-18).
ARM_API_VERSION: Final = "2022-04-01"
GUID: Final = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_PERMISSION: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SCOPE_PATH: Final = re.compile(r"^/[A-Za-z0-9._()/-]{1,1023}$")


@dataclass(slots=True)
class ReadOutcome:
    entitlements: list[EntitlementObservation] = field(default_factory=list)
    reason: str | None = None
    truncated: bool = False
    skipped: int = 0

    @property
    def complete(self) -> bool:
        return self.reason is None and not self.truncated


def _text(item: Mapping[str, Any], *path: str) -> str | None:
    value: Any = item
    for key in path:
        if not isinstance(value, Mapping):
            return None
        value = value.get(key)
    return value if isinstance(value, str) and value else None


def _outcome(listed: ListResult) -> ReadOutcome:
    return ReadOutcome(reason=listed.reason, truncated=listed.truncated)


async def lookup_object_id(
    http: httpx.AsyncClient, graph: str, client_id: str, token: SecretValue, budget: Budget
) -> tuple[str | None, str | None]:
    """``GET /v1.0/servicePrincipals(appId='{appId}')`` -> the object id, or a reason code."""
    if not GUID.fullmatch(client_id):
        return None, "identity_lookup_unsupported"
    body, reason = await get_object(
        http, f"https://{graph}/v1.0/servicePrincipals(appId='{client_id}')", token, budget
    )
    if body is None:
        return None, reason
    object_id = _text(body, "id")
    if object_id is None or not GUID.fullmatch(object_id):
        return None, "identity_vendor_error"
    return object_id.lower(), None


async def read_app_role_assignments(
    http: httpx.AsyncClient, graph: str, object_id: str, token: SecretValue, budget: Budget
) -> ReadOutcome:
    """``GET /v1.0/servicePrincipals/{id}/appRoleAssignments`` (roles granted TO the identity)."""
    url = f"https://{graph}/v1.0/servicePrincipals/{object_id}/appRoleAssignments"
    listed = await get_list(http, url, token, budget)
    out = _outcome(listed)
    for item in listed.items:
        role, resource = _text(item, "appRoleId"), _text(item, "resourceId")
        if role is None or resource is None or not GUID.fullmatch(role):
            out.skipped += 1
            continue
        if not GUID.fullmatch(resource):
            out.skipped += 1
            continue
        out.entitlements.append(
            EntitlementObservation(
                grant_kind="app_role_assignment",
                role_or_permission=role.lower(),
                target_kind="entra_object",
                target_ref=resource.lower(),
                source="entra_graph",
            )
        )
    return out


async def read_delegated_grants(
    http: httpx.AsyncClient, graph: str, object_id: str, token: SecretValue, budget: Budget
) -> ReadOutcome:
    """``GET /v1.0/servicePrincipals/{id}/oauth2PermissionGrants``: one entitlement per scope."""
    url = f"https://{graph}/v1.0/servicePrincipals/{object_id}/oauth2PermissionGrants"
    listed = await get_list(http, url, token, budget)
    out = _outcome(listed)
    for item in listed.items:
        resource, scopes = _text(item, "resourceId"), _text(item, "scope")
        if resource is None or scopes is None or not GUID.fullmatch(resource):
            out.skipped += 1
            continue
        for permission in scopes.split():
            if not _PERMISSION.fullmatch(permission):
                out.skipped += 1
                continue
            out.entitlements.append(
                EntitlementObservation(
                    grant_kind="delegated_permission_grant",
                    role_or_permission=permission,
                    target_kind="entra_object",
                    target_ref=resource.lower(),
                    source="entra_graph",
                )
            )
    return out


async def read_directory_roles(
    http: httpx.AsyncClient, graph: str, object_id: str, token: SecretValue, budget: Budget
) -> ReadOutcome:
    """``GET /v1.0/roleManagement/directory/roleAssignments?$filter=principalId eq '{id}'``."""
    url = (
        f"https://{graph}/v1.0/roleManagement/directory/roleAssignments"
        f"?$filter=principalId eq '{object_id}'"
    )
    listed = await get_list(http, url, token, budget)
    out = _outcome(listed)
    for item in listed.items:
        role = _text(item, "roleDefinitionId")
        scope = _text(item, "directoryScopeId")
        if role is None or not GUID.fullmatch(role):
            out.skipped += 1
            continue
        out.entitlements.append(
            EntitlementObservation(
                grant_kind="directory_role",
                role_or_permission=role.lower(),
                scope_ref=scope if scope is not None and _SCOPE_PATH.fullmatch(scope) else None,
                target_kind="tenant",
                source="entra_graph",
            )
        )
    return out


async def read_arm_role_assignments(
    http: httpx.AsyncClient,
    arm: str,
    scopes: tuple[str, ...],
    object_id: str,
    token: SecretValue,
    budget: Budget,
) -> ReadOutcome:
    """``GET {scope}/providers/Microsoft.Authorization/roleAssignments?$filter=assignedTo(...)``
    at each operator-authorized scope; the outcome is complete only if every scope answered."""
    out = ReadOutcome()
    for scope in scopes:
        url = (
            f"https://{arm}{scope}/providers/Microsoft.Authorization/roleAssignments"
            f"?api-version={ARM_API_VERSION}&$filter=assignedTo('{object_id}')"
        )
        listed = await get_list(http, url, token, budget)
        out.truncated = out.truncated or listed.truncated
        if listed.reason is not None and out.reason is None:
            out.reason = listed.reason
        for item in listed.items:
            definition = _text(item, "properties", "roleDefinitionId")
            at = _text(item, "properties", "scope")
            if definition is None or at is None or not _SCOPE_PATH.fullmatch(definition):
                out.skipped += 1
                continue
            if not _SCOPE_PATH.fullmatch(at):
                out.skipped += 1
                continue
            role = definition.rstrip("/").rsplit("/", 1)[-1]
            if not GUID.fullmatch(role):
                out.skipped += 1
                continue
            out.entitlements.append(
                EntitlementObservation(
                    grant_kind="azure_role_assignment",
                    role_or_permission=role.lower(),
                    role_definition_ref=definition,
                    scope_ref=at,
                    target_kind="arm_scope",
                    target_ref=at,
                    source="arm",
                )
            )
    return out
