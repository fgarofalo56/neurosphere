"""Role -> access map (PRP-118 AC5): data file with sources; unknown is admin, never read."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from neurosphere_core.catalog.identity import (
    UNMAPPED_ROLE,
    EntitlementObservation,
    RoleAccessMap,
    to_entitlement,
)
from neurosphere_core.catalog.identity.role_map import ROLE_ACCESS_FILE

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
BLOB_READER = "2a2b9908-6ea1-4ae2-8e65-a410df84e7d1"


def test_file_names_a_source_url_and_retrieval_for_every_source() -> None:
    raw = yaml.safe_load(ROLE_ACCESS_FILE.read_text(encoding="utf-8"))
    for entry in raw["sources"].values():
        assert entry["url"] and entry["retrieved"]
    RoleAccessMap.load()


def test_known_role_maps_directly_case_insensitive() -> None:
    found = RoleAccessMap.load().lookup("azure_role_assignment", BLOB_READER.upper())
    assert (found.plane, found.access, found.reason) == ("data", "read", None)
    assert found.name == "Storage Blob Data Reader"


@pytest.mark.parametrize("permission", ["Application.ReadWrite.All", "Directory.ReadWrite.All"])
def test_tenant_escalating_permissions_are_control_plane_admin(permission: str) -> None:
    """Both can grant themselves further roles, so they are admin, not write."""
    found = RoleAccessMap.load().lookup("delegated_permission_grant", permission)
    assert (found.plane, found.access, found.reason) == ("control", "admin", None)


@pytest.mark.parametrize(
    "kind,role",
    [
        ("azure_role_assignment", "00000000-0000-4000-8000-00000000ffff"),
        ("app_role_assignment", "00000000-0000-4000-8000-0000000000c1"),
        ("directory_role", "00000000-0000-4000-8000-0000000000d1"),
        ("delegated_permission_grant", "Mail.ReadWrite"),
        ("delegated_permission_grant", "application.read.all"),  # names are exact
        ("data_plane_acl", "anything"),
    ],
)
def test_unknown_role_is_admin_with_reason_never_read(kind: str, role: str) -> None:
    found = RoleAccessMap.load().lookup(kind, role)
    assert found.access == "admin"
    assert found.reason == UNMAPPED_ROLE


def test_to_entitlement_carries_every_contract_field() -> None:
    obs = EntitlementObservation(
        grant_kind="azure_role_assignment",
        role_or_permission=BLOB_READER,
        role_definition_ref=f"/providers/Microsoft.Authorization/roleDefinitions/{BLOB_READER}",
        scope_ref="/subscriptions/sub-synthetic-1/resourceGroups/rg-demo",
        target_kind="arm_scope",
        target_ref="/subscriptions/sub-synthetic-1/resourceGroups/rg-demo",
        source="arm",
    )
    ent = to_entitlement(obs, RoleAccessMap.load(), first_observed=NOW, last_observed=NOW)
    dumped = ent.model_dump(mode="json")
    assert dumped["role_or_permission"] == "Storage Blob Data Reader"
    assert dumped["plane"] == "data" and dumped["access"] == "read"
    assert dumped["access_reason"] is None and dumped["valid_to"] is None
    assert dumped["scope_ref"].endswith("rg-demo")


def test_unmapped_entitlement_says_why() -> None:
    obs = EntitlementObservation(
        grant_kind="app_role_assignment",
        role_or_permission="00000000-0000-4000-8000-0000000000c1",
        target_kind="entra_object",
        target_ref="00000000-0000-4000-8000-0000000000c2",
        source="entra_graph",
    )
    ent = to_entitlement(obs, RoleAccessMap.load(), first_observed=NOW, last_observed=NOW)
    assert ent.access == "admin"
    assert ent.access_reason is not None and ent.access_reason.root == UNMAPPED_ROLE


@pytest.mark.parametrize(
    "body",
    [
        "sources: {}\n",
        "sources: {a: {url: x}}\nazure_role_assignment: {}\n",
        (
            "sources: {a: {url: x, retrieved: y}}\nazure_role_assignment: "
            "{r: {plane: data, access: read, source: missing}}\n"
            "app_role_assignment: {}\ndelegated_permission_grant: {}\ndirectory_role: {}\n"
        ),
        (
            "sources: {a: {url: x, retrieved: y}}\nazure_role_assignment: "
            "{r: {plane: data, access: everything, source: a}}\n"
            "app_role_assignment: {}\ndelegated_permission_grant: {}\ndirectory_role: {}\n"
        ),
    ],
)
def test_a_malformed_file_is_refused(tmp_path: Path, body: str) -> None:
    path = tmp_path / "r.yaml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError):
        RoleAccessMap.load(path)
