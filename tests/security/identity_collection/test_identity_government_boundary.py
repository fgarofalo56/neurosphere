"""PRP-118 AC8: a Government config calls only Government Graph and ARM hosts, asks only
Government token scopes, and the descriptor cannot reach a Commercial host from Government."""

from __future__ import annotations

import pytest
from entra_identity_tests.entra_fakes import (  # pyright: ignore[reportMissingImports]
    SCOPE,
    Recorder,
    Tokens,
    config,
    context,
    ident,
    tenant,
)
from neurosphere_connector_entra_identity import DESCRIPTOR, EntraIdentityConnector
from neurosphere_connector_entra_identity.hosts import CLOUD_HOSTS

COMMERCIAL_HOSTS = {"graph.microsoft.com", "management.azure.com"}
GOVERNMENT_HOSTS = {"graph.microsoft.us", "management.usgovcloudapi.net"}
ALL_ON = {"arm_scopes": SCOPE, "include_directory_roles": True, "include_delegated_grants": True}


def test_cloud_host_tables_do_not_overlap() -> None:
    gov, com = CLOUD_HOSTS["government"], CLOUD_HOSTS["commercial"]
    assert {gov.graph, gov.arm} == GOVERNMENT_HOSTS
    assert {com.graph, com.arm} == COMMERCIAL_HOSTS
    assert not {gov.graph, gov.arm} & {com.graph, com.arm}


@pytest.mark.parametrize("status", [{}, {"appRoleAssignments": 403}, {"roleAssignments": 429}])
async def test_government_run_never_touches_commercial(status: dict[str, int]) -> None:
    recorder, tokens = Recorder(tenant(status=status)), Tokens()
    ctx, sink = context(
        recorder,
        targets=[ident(1), ident(2)],
        cfg=config(cloud="government", settings=ALL_ON),
        tokens=tokens,
    )
    await EntraIdentityConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    assert recorder.hosts <= GOVERNMENT_HOSTS
    assert not recorder.hosts & COMMERCIAL_HOSTS
    assert all(".us/" in s or "usgovcloudapi" in s for s in tokens.asked)
    assert sink.records, "the run produced no observation"


def test_descriptor_lists_exactly_the_two_verified_clouds() -> None:
    # The runner refuses any cloud the descriptor does not list (connector_cloud_unsupported).
    assert DESCRIPTOR.supported_clouds == ("commercial", "government")
    assert set(DESCRIPTOR.allowed_hosts) == COMMERCIAL_HOSTS | GOVERNMENT_HOSTS
