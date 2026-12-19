"""Government boundary (PRP-118 AC8): a Government run calls only Government hosts."""

from __future__ import annotations

from neurosphere_connector_entra_identity import DESCRIPTOR, EntraIdentityConnector
from neurosphere_connector_entra_identity.hosts import CLOUD_HOSTS

from .entra_fakes import SCOPE, Recorder, Tokens, config, context, ident, tenant

ALL_ON = {"arm_scopes": SCOPE, "include_directory_roles": True, "include_delegated_grants": True}
GOV = {"graph.microsoft.us", "management.usgovcloudapi.net"}
COMMERCIAL = {"graph.microsoft.com", "management.azure.com"}


async def _hosts(cloud: str) -> tuple[set[str], list[str]]:
    recorder, tokens = Recorder(tenant()), Tokens()
    ctx, sink = context(
        recorder, targets=[ident()], cfg=config(cloud=cloud, settings=ALL_ON), tokens=tokens
    )
    await EntraIdentityConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    assert sink.records[0].collection == "collected"
    return recorder.hosts, tokens.asked


async def test_government_uses_only_government_hosts_and_scopes() -> None:
    hosts, scopes = await _hosts("government")
    assert hosts == GOV
    assert not hosts & COMMERCIAL
    assert scopes == [
        "https://graph.microsoft.us/.default",
        "https://management.usgovcloudapi.net/.default",
    ]


async def test_commercial_uses_only_commercial_hosts() -> None:
    hosts, scopes = await _hosts("commercial")
    assert hosts == COMMERCIAL
    assert all("usgov" not in s and ".us/" not in s for s in scopes)


def test_descriptor_declares_exactly_the_verified_hosts_and_clouds() -> None:
    assert set(DESCRIPTOR.allowed_hosts) == GOV | COMMERCIAL
    assert DESCRIPTOR.supported_clouds == ("commercial", "government")
    assert set(CLOUD_HOSTS) == {"commercial", "government"}
    assert DESCRIPTOR.credential_kinds == ("managed_identity",)
