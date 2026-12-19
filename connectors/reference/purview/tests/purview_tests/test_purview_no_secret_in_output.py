"""No token, header, display name, description or response body leaves the connector."""

from __future__ import annotations

import logging

import httpx
import pytest
from neurosphere_connector_purview import DESCRIPTOR, PurviewConnector

from .purview_fakes import FAKE_TOKEN, Recorder, account, context

FORBIDDEN = (
    FAKE_TOKEN,
    "Bearer",
    "SYNTHETIC-DISPLAY-NAME",
    "SYNTHETIC-DESCRIPTION",
    "SYNTHETIC-BODY",
)


@pytest.mark.parametrize("status", [None, {"search": 403}, {"lineage": 500}])
async def test_observations_logs_and_result_carry_no_secret_or_body(
    status: dict[str, int] | None, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    recorder = Recorder(account(status=status))
    ctx, sink = context(recorder)
    result = await PurviewConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    text = (
        "\n".join(r.model_dump_json() for r in sink.runs) + result.model_dump_json() + caplog.text
    )
    for needle in FORBIDDEN:
        assert needle not in text
    assert all(r.headers["Authorization"].endswith(FAKE_TOKEN) for r in recorder.requests)


async def test_a_transport_error_carries_no_token() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unreachable")

    ctx, _ = context(Recorder(boom))
    with pytest.raises(httpx.ConnectError) as info:
        await PurviewConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    assert FAKE_TOKEN not in repr(info.value)
