"""No token, header, tag owner value or response body leaves the connector."""

from __future__ import annotations

import logging

import httpx
import pytest
from neurosphere_connector_unity_catalog import DESCRIPTOR, UnityCatalogConnector

from .unity_fakes import FAKE_TOKEN, Recorder, context, workspace

FORBIDDEN = (FAKE_TOKEN, "Bearer", "SYNTHETIC-BODY", "SYNTHETIC-OWNER")


@pytest.mark.parametrize(
    "status", [None, {"TABLE_TAGS": 403}, {"TABLE_LINEAGE": 500}, {"GOVERNED_TAGS": 404}]
)
async def test_observations_logs_and_result_carry_no_secret_or_body(
    status: dict[str, int] | None, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    recorder = Recorder(workspace(status=status))
    ctx, sink = context(recorder)
    result = await UnityCatalogConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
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
        await UnityCatalogConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    assert FAKE_TOKEN not in repr(info.value)
