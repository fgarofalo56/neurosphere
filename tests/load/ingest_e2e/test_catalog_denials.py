"""Catalog 403 handling and the runner preflight (offline: fake transports, no network)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from . import run_ingest_e2e as cli
from .probe import (
    REASON_TARGET_UNRESOLVED,
    CatalogDeniedError,
    HttpxCatalogReader,
    ProbeConfig,
    ProbeSample,
    ProbeTarget,
    run_probe,
)
from .profiles import LOAD_DOMAIN, PROBE_DOMAIN
from .test_probe_logic import TARGET, FakeFeed, FakePoster, SimClock

REAL_ASYNC_CLIENT = httpx.AsyncClient
AGENT = "commercial:synthco:agent:probe-x"


def _reader(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> HttpxCatalogReader:
    """A real HttpxCatalogReader whose httpx client is served by ``handler`` (no socket)."""
    real = REAL_ASYNC_CLIENT
    transport = httpx.MockTransport(handler)

    def make(**kwargs: Any) -> httpx.AsyncClient:
        return real(transport=transport, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", make)
    return HttpxCatalogReader(base_url="http://api.invalid", bearer_token="reader-test-value")


def _answer(status: int, body: Any = None) -> Callable[[httpx.Request], httpx.Response]:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body)

    return handler


def test_404_and_403_target_unresolved_mean_not_yet_visible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for status, body in ((404, {"reason": "not_found"}), (403, {"reason": "target_unresolved"})):
        reader = _reader(monkeypatch, _answer(status, body))
        assert asyncio.run(reader.entity_visible(AGENT)) is False


def test_200_is_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = _reader(monkeypatch, _answer(200, {"id": AGENT}))
    assert asyncio.run(reader.entity_visible(AGENT)) is True


@pytest.mark.parametrize(
    ("status", "body", "reason"),
    [
        (403, {"reason": "permission_missing"}, "permission_missing"),
        (403, {"reason": "target_out_of_scope"}, "target_out_of_scope"),
        (403, None, "unknown"),
        (401, {"reason": "token_invalid"}, "token_invalid"),
    ],
)
def test_other_denials_surface_as_errors(
    monkeypatch: pytest.MonkeyPatch, status: int, body: Any, reason: str
) -> None:
    reader = _reader(monkeypatch, _answer(status, body))
    with pytest.raises(CatalogDeniedError) as caught:
        asyncio.run(reader.entity_visible(AGENT))
    assert (caught.value.status, caught.value.reason) == (status, reason)


def test_a_server_error_is_not_a_denial(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = _reader(monkeypatch, _answer(503, {"reason": "unavailable"}))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(reader.entity_visible(AGENT))


class DenyingCatalog:
    """Refuses every read with a real denial (never becomes visible)."""

    def __init__(self, reason: str = "permission_missing") -> None:
        self.reason = reason
        self.reads = 0

    async def entity_visible(self, entity_id: str) -> bool:
        self.reads += 1
        raise CatalogDeniedError(403, self.reason)


def _probe(catalog: Any, clock: SimClock, map_delay: float | None) -> ProbeSample:
    coro = run_probe(
        TARGET,
        "probe-x-00001-deadbeef",
        poster=FakePoster(),
        catalog=catalog,
        feed=FakeFeed(clock, map_delay),
        clock=clock,
        config=ProbeConfig(
            timeout_seconds=30.0,
            catalog_poll_seconds=0.5,
            map_poll_seconds=0.125,
            max_consecutive_denials=3,
        ),
    )
    return asyncio.run(clock.drive(coro))


def test_consecutive_real_denials_stop_catalog_polling_and_are_counted_by_reason() -> None:
    clock = SimClock()
    catalog = DenyingCatalog()
    sample = _probe(catalog, clock, map_delay=0.2)
    assert catalog.reads == 3  # stopped after 3 in a row, not polled for the whole timeout
    assert sample.catalog_denials == {"permission_missing": 3}
    assert sample.catalog_aborted is True
    assert sample.catalog_errors == 0
    assert sample.catalog_seconds is None
    assert sample.map_seconds is not None  # the other observation point is unaffected
    assert clock.now() < 30.0


def test_a_denial_then_success_is_not_aborted() -> None:
    clock = SimClock()

    class Flaky:
        def __init__(self) -> None:
            self.reads = 0

        async def entity_visible(self, entity_id: str) -> bool:
            self.reads += 1
            if self.reads <= 2:
                raise CatalogDeniedError(403, "permission_missing")
            return True

    sample = _probe(Flaky(), clock, map_delay=0.1)
    assert sample.catalog_denials == {"permission_missing": 2}
    assert sample.catalog_aborted is False
    assert sample.catalog_seconds is not None


def test_probe_domain_default_is_a_canonical_domain_id_not_the_load_label() -> None:
    assert PROBE_DOMAIN == "commercial:synthco:sandbox:domain:dom-001"
    assert PROBE_DOMAIN != LOAD_DOMAIN
    assert cli.build_parser().get_default("probe_domain") == PROBE_DOMAIN


def test_probe_target_carries_the_domain_into_the_marker_event() -> None:
    target = ProbeTarget("commercial", "synthco", "dev-source", PROBE_DOMAIN, "probe-producer")
    assert target.domain_id.count(":") == 4


# -- preflight ----------------------------------------------------------------------------------


class ScriptedCatalog:
    def __init__(self, outcome: bool | Exception) -> None:
        self.outcome = outcome

    async def entity_visible(self, entity_id: str) -> bool:
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _ready(status: int | Exception) -> Callable[[], Any]:
    async def ready() -> int:
        if isinstance(status, Exception):
            raise status
        return status

    return ready


@pytest.mark.parametrize("visible", [True, False])
def test_preflight_passes_when_ready_and_the_reader_is_accepted(visible: bool) -> None:
    assert asyncio.run(cli.preflight(_ready(200), ScriptedCatalog(visible), AGENT)) == []


@pytest.mark.parametrize("status", [401, 403])
def test_preflight_stops_on_a_refused_reader_token(status: int) -> None:
    catalog = ScriptedCatalog(CatalogDeniedError(status, "permission_missing"))
    problems = asyncio.run(cli.preflight(_ready(200), catalog, AGENT))
    assert len(problems) == 1
    assert f"{status} permission_missing" in problems[0] and "reader token" in problems[0]


def test_preflight_reports_readiness_and_catalog_failures_separately() -> None:
    problems = asyncio.run(
        cli.preflight(_ready(503), ScriptedCatalog(ConnectionError("down")), AGENT)
    )
    assert any("503" in p for p in problems)
    assert any("ConnectionError" in p for p in problems)
    problems = asyncio.run(cli.preflight(_ready(OSError("refused")), ScriptedCatalog(True), AGENT))
    assert problems == ["readiness check failed: OSError"]


def test_target_unresolved_reason_constant_matches_the_api() -> None:
    assert REASON_TARGET_UNRESOLVED == "target_unresolved"


def test_a_failed_preflight_exits_2_before_any_load(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in cli.REQUIRED_ENV_NAMES:
        monkeypatch.setenv(name, "x")

    async def refused(_args: Any, _token: str) -> list[str]:
        return ["the reader token was refused by the catalog (403 permission_missing)"]

    def no_load(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("load started after a failed preflight")

    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda _name: object())
    monkeypatch.setattr(cli, "run_preflight", refused)
    monkeypatch.setattr(cli, "_execute", no_load)
    assert cli.main(["pilot-1k", "--host", "http://127.0.0.1:8000"]) == 2
    err = capsys.readouterr().err
    assert "preflight failed" in err and "permission_missing" in err


def test_help_documents_the_grants_and_the_producer_store_setting() -> None:
    doc = cli.__doc__ or ""
    assert "--grants-only" in doc and "NS_ENTRA_TENANT_ID" in doc
    assert "NS_INGEST_PRODUCER_STORE=true" in doc
