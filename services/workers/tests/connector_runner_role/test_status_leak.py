"""No exception text, token or userinfo URL reaches a status document, a log line or the audit."""

from __future__ import annotations

import logging

import httpx
import pytest
from neurosphere_connector import RunContext, RunResult
from neurosphere_core.errors import DependencyTransientError
from neurosphere_workers.connector_runner import reason_of

from .connector_runner_support import (
    CUSTOMER,
    FAKE_TOKEN,
    USERINFO_URL,
    World,
    audit_text,
    make_config,
    make_descriptor,
    run_once,
)

LEAKS = (FAKE_TOKEN, USERINFO_URL, "hunter2fake", "svc:")


def _everything(world: World, caplog: pytest.LogCaptureFixture, status_json: str) -> str:
    records = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    return "\n".join([status_json, records, audit_text(world)])


async def _status_json(world: World, config_id: str = "cfg-a") -> str:
    status = await world.statuses.get(CUSTOMER, config_id)
    assert status is not None
    return status.model_dump_json()


async def test_exception_text_with_token_and_userinfo_is_never_stored_or_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def boom(_ctx: RunContext) -> RunResult:
        try:
            raise ValueError(f"{FAKE_TOKEN} leaked via {USERINFO_URL}")
        except ValueError as cause:
            raise RuntimeError(f"upstream said {FAKE_TOKEN} at {USERINFO_URL}") from cause

    world = World()
    runner = world.runner([make_descriptor(collect=boom)], [make_config()])
    with caplog.at_level(logging.DEBUG):
        await run_once(runner)
    status_json = await _status_json(world)
    blob = _everything(world, caplog, status_json)
    for leak in LEAKS:
        assert leak not in blob
    assert '"reason":"connector_error"' in status_json.replace(" ", "")


async def test_taxonomy_error_detail_and_unsafe_reason_are_not_stored(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def boom(_ctx: RunContext) -> RunResult:
        raise DependencyTransientError(f"detail {FAKE_TOKEN} {USERINFO_URL}", reason=FAKE_TOKEN)

    world = World()
    runner = world.runner([make_descriptor(collect=boom)], [make_config()])
    with caplog.at_level(logging.DEBUG):
        await run_once(runner)
    status_json = await _status_json(world)
    blob = _everything(world, caplog, status_json)
    for leak in LEAKS:
        assert leak not in blob
    assert "dependency_transient" in status_json  # the code, since the reason was not a code


async def test_a_clean_reason_code_is_kept() -> None:
    assert reason_of(DependencyTransientError("x", reason="vendor_down")) == "vendor_down"
    assert reason_of(httpx.ConnectError(f"{FAKE_TOKEN}")) == "connector_unreachable"
    assert reason_of(httpx.ReadTimeout(f"{FAKE_TOKEN}")) == "connector_run_timeout"


async def test_non_taxonomy_exception_attributes_are_not_trusted() -> None:
    class SneakyError(Exception):
        reason = FAKE_TOKEN

    assert reason_of(SneakyError(FAKE_TOKEN)) == "connector_error"


async def test_secret_reader_failure_text_never_escapes_and_the_pseudonymizer_fails_closed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def needs_salt(ctx: RunContext) -> RunResult:
        ctx.pseudonymize("vendor-user-1")
        return RunResult()

    world = World()  # the fake reader raises text with a token and a userinfo URL
    cfg = make_config(
        settings={"pseudonym_salt_uri": "https://vault-demo.vault.azure.net/secrets/salt"}
    )
    runner = world.runner([make_descriptor(collect=needs_salt)], [cfg])
    with caplog.at_level(logging.DEBUG):
        await run_once(runner)
    status = await world.statuses.get(CUSTOMER, "cfg-a")
    assert status is not None
    assert status.reason == "connector_salt_unavailable" and status.state == "failing"
    blob = _everything(world, caplog, status.model_dump_json())
    for leak in LEAKS:
        assert leak not in blob


async def test_failed_sink_write_is_audited_by_reason_code_only() -> None:
    async def bad_usage(ctx: RunContext) -> RunResult:
        await ctx.inventory.create(entity_kind="agent", natural_key="x", attributes={})
        return RunResult()

    world = World()
    runner = world.runner([make_descriptor(collect=bad_usage)], [make_config()])
    await run_once(runner)
    status = await world.statuses.get(CUSTOMER, "cfg-a")
    assert status is not None
    assert status.reason == "inventory_entity_invalid"
    assert "Traceback" not in audit_text(world)
