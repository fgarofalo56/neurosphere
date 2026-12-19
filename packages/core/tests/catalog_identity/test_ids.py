"""Deterministic identity ids (PRP-118 AC2, id part): never from a display name."""

from __future__ import annotations

import inspect

import pytest
from neurosphere_core.catalog.identity import (
    entitled_to_edge_id,
    entitlement_key,
    resource_within,
    runs_as_edge_id,
    workload_identity_id,
)
from neurosphere_core.catalog.identity.ids import CANONICAL_ID_PATTERN

from .identity_support import CLIENT_A, CLIENT_B, NS, RG


def test_same_client_id_same_identity_any_case() -> None:
    a = workload_identity_id("commercial", NS, client_id=CLIENT_A)
    b = workload_identity_id("commercial", NS, client_id=CLIENT_A.upper())
    assert a == b
    assert a != workload_identity_id("commercial", NS, client_id=CLIENT_B)
    assert a.startswith(f"commercial:{NS}:entra:workload_identity:c-")


def test_cloud_and_customer_are_part_of_the_id() -> None:
    a = workload_identity_id("commercial", NS, client_id=CLIENT_A)
    assert a != workload_identity_id("government", NS, client_id=CLIENT_A)
    assert a != workload_identity_id("commercial", "other", client_id=CLIENT_A)


def test_resource_id_normalised_by_segments() -> None:
    rid = f"{RG}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/bot-mi"
    a = workload_identity_id("commercial", NS, resource_id=rid)
    assert a == workload_identity_id("commercial", NS, resource_id=rid.lower())
    upper = rid.replace("Microsoft.", "MICROSOFT.")
    assert a == workload_identity_id("commercial", NS, resource_id=upper)
    assert ":r-" in a


def test_client_id_wins_over_resource_id() -> None:
    rid = f"{RG}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/bot-mi"
    assert workload_identity_id(
        "commercial", NS, client_id=CLIENT_A, resource_id=rid
    ) == workload_identity_id("commercial", NS, client_id=CLIENT_A)


@pytest.mark.parametrize(
    "kwargs",
    [{}, {"client_id": "not-a-guid"}, {"resource_id": "rg-only"}, {"client_id": ""}],
)
def test_invalid_inputs_are_refused(kwargs: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        workload_identity_id("commercial", NS, **kwargs)


def test_no_display_name_parameter_exists() -> None:
    params = set(inspect.signature(workload_identity_id).parameters)
    assert params == {"cloud", "customer", "client_id", "resource_id"}


def test_edge_ids_are_canonical_and_deterministic() -> None:
    import re

    ident = workload_identity_id("commercial", NS, client_id=CLIENT_A)
    src = f"commercial:{NS}:foundry:agent_version:bot/v1"
    assert runs_as_edge_id("commercial", NS, src, ident) == runs_as_edge_id(
        "commercial", NS, src, ident
    )
    key = entitlement_key("azure_role_assignment", "Reader", RG)
    target = f"commercial:{NS}:foundry:grounding_source:idx"
    eid = entitled_to_edge_id("commercial", NS, ident, target, key)
    assert re.fullmatch(CANONICAL_ID_PATTERN, eid)
    assert eid != entitled_to_edge_id(
        "commercial", NS, ident, target, entitlement_key("azure_role_assignment", "Reader", None)
    )


def test_scope_comparison_is_by_segment_never_substring() -> None:
    assert resource_within(f"{RG}/providers/x/y", RG)
    assert resource_within(RG.upper(), RG)
    assert not resource_within(f"{RG}-other/providers/x/y", RG)
    assert not resource_within("/subscriptions/sub-synthetic-1", RG)
    assert not resource_within(RG, "")
