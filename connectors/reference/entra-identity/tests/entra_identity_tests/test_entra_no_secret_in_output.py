"""No token, header, display name or response body leaves the connector (PRP-118 AC7)."""

from __future__ import annotations

import logging

import httpx
import pytest
from neurosphere_connector_entra_identity import DESCRIPTOR, EntraIdentityConnector

from .entra_fakes import FAKE_TOKEN, SCOPE, Recorder, config, context, ident, tenant

ALL_ON = {"arm_scopes": SCOPE, "include_directory_roles": True, "include_delegated_grants": True}
FORBIDDEN = (
    FAKE_TOKEN,
    "Bearer",
    "SYNTHETIC-DISPLAY-NAME",
    "SYNTHETIC-RESOURCE-NAME",
    "SYNTHETIC-BODY",
)


@pytest.mark.parametrize("status", [None, {"appRoleAssignments": 403}, {"roleAssignments": 500}])
async def test_observations_logs_and_result_carry_no_secret_or_body(
    status: dict[str, int] | None, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    recorder = Recorder(tenant(status=status))
    ctx, sink = context(recorder, targets=[ident()], cfg=config(settings=ALL_ON))
    result = await EntraIdentityConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    text = "\n".join(o.model_dump_json() for o in sink.records)
    text += result.model_dump_json() + caplog.text
    for needle in FORBIDDEN:
        assert needle not in text
    # The token travels only in the Authorization header of the vendor request.
    assert all(r.headers["Authorization"].endswith(FAKE_TOKEN) for r in recorder.requests)


async def test_a_transport_error_carries_no_token() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unreachable")

    ctx, _ = context(Recorder(boom), targets=[ident()])
    with pytest.raises(httpx.ConnectError) as info:
        await EntraIdentityConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    assert FAKE_TOKEN not in repr(info.value) and FAKE_TOKEN not in str(info.value)
