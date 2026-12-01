"""PRP-67 item 1: hosted probes never default to localhost; they report ``probe_unconfigured``."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient
from neurosphere_api.app import create_app
from neurosphere_api.health import HttpProbe, TcpProbe, probes_from_env, run_probes
from neurosphere_api.health.probes import DependencyProbe
from neurosphere_core.cloud import Settings

NAMES = ("cosmos", "eventhubs", "blob")
VARS = {
    "cosmos": "NS_PROBE_COSMOS_URL",
    "eventhubs": "NS_PROBE_EVENTHUBS_HOSTPORT",
    "blob": "NS_PROBE_BLOB_HOSTPORT",
}
ALL_SET = {
    "NS_PROBE_COSMOS_URL": "https://cosmos.example.invalid/",
    "NS_PROBE_EVENTHUBS_HOSTPORT": "eh.example.invalid:5671",
    "NS_PROBE_BLOB_HOSTPORT": "blob.example.invalid:443",
}


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        pytest.fail("a connection was attempted")

    monkeypatch.setattr(asyncio, "open_connection", refuse)
    monkeypatch.setattr(httpx.AsyncClient, "__init__", refuse)


def _by_name(probes: tuple[DependencyProbe, ...]) -> dict[str, DependencyProbe]:
    return {p.name: p for p in probes}


@pytest.mark.parametrize("missing", NAMES)
@pytest.mark.parametrize("blank", [None, "", "   "])
@pytest.mark.parametrize("ns_env", ["hosted", "Prod", " dev ", ""])
def test_missing_or_blank_var_is_unconfigured_without_connecting(
    no_network: None, missing: str, blank: str | None, ns_env: str
) -> None:
    env = {**ALL_SET, "NS_ENV": ns_env}
    if blank is None:
        del env[VARS[missing]]
    else:
        env[VARS[missing]] = blank
    probes = _by_name(probes_from_env(env))
    assert tuple(probes) == NAMES
    assert asyncio.run(probes[missing].check()) == "probe_unconfigured"
    assert asyncio.run(run_probes([probes[missing]], 1.0)) == {missing: "probe_unconfigured"}


def test_non_local_with_nothing_set_has_no_localhost() -> None:
    probes = probes_from_env({"NS_ENV": "hosted"})
    assert [p.name for p in probes] == list(NAMES)
    assert not any(isinstance(p, TcpProbe | HttpProbe) for p in probes)
    for probe in probes:
        assert "localhost" not in repr(vars(probe))
        assert "127.0.0.1" not in repr(vars(probe))


def test_non_local_with_all_set_builds_real_probes() -> None:
    probes = _by_name(probes_from_env({"NS_ENV": "hosted", **ALL_SET}))
    assert isinstance(probes["cosmos"], HttpProbe)
    assert isinstance(probes["eventhubs"], TcpProbe)
    assert isinstance(probes["blob"], TcpProbe)


@pytest.mark.parametrize("ns_env", ["local", " LOCAL ", None])
def test_local_and_unset_keep_emulator_defaults(ns_env: str | None) -> None:
    env = {} if ns_env is None else {"NS_ENV": ns_env}
    probes = _by_name(probes_from_env(env))
    assert isinstance(probes["cosmos"], HttpProbe)
    assert probes["cosmos"]._url == "http://localhost:8081/"  # type: ignore[attr-defined]
    assert isinstance(probes["eventhubs"], TcpProbe)
    assert (probes["eventhubs"]._host, probes["eventhubs"]._port) == ("localhost", 5672)  # type: ignore[attr-defined]
    assert isinstance(probes["blob"], TcpProbe)
    assert (probes["blob"]._host, probes["blob"]._port) == ("localhost", 10000)  # type: ignore[attr-defined]


def test_unexpected_probe_value_still_fails_closed() -> None:
    class Odd:
        name = "odd"

        async def check(self) -> str:
            return "banana"

    result = asyncio.run(run_probes([Odd()], 1.0))  # type: ignore[list-item]
    assert result == {"odd": "unavailable"}


def test_readyz_is_503_with_probe_unconfigured(
    monkeypatch: pytest.MonkeyPatch, no_network: None
) -> None:
    for var in VARS.values():
        monkeypatch.delenv(var, raising=False)
    app = create_app(Settings())
    app.state.health_probes = probes_from_env({"NS_ENV": "hosted"})
    response = TestClient(app).get("/readyz")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["dependencies"] == {n: "probe_unconfigured" for n in NAMES}
    assert "localhost" not in response.text
