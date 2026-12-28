"""PRP-95 criterion 6: ``NS_TELEMETRY_EXPORTER`` and the OTLP exporter, over loopback only."""

from __future__ import annotations

import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, NoReturn

import pytest
from neurosphere_core.cloud.profile import CloudName
from neurosphere_core.cloud.settings import Settings
from neurosphere_core.observability import configure_telemetry, telemetry

_DEV = Settings(env="dev", cloud=CloudName.COMMERCIAL)


@pytest.fixture
def receiver() -> Iterator[tuple[str, list[tuple[str, str | None, int]]]]:
    seen: list[tuple[str, str | None, int]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["content-length"]))
            seen.append((self.path, self.headers.get("x-scope"), len(body)))
            self.send_response(200)
            self.end_headers()

        def log_message(self, format: str, *args: Any) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()
        server.server_close()


def _emit(t: telemetry.Telemetry) -> None:
    t.slo.record_api_request(route="/x", method="GET", status_code=200, duration_ms=1.0)
    with t.tracer("x").start_as_current_span("op"):
        pass
    t.meter_provider.force_flush()
    t.tracer_provider.force_flush()
    t.shutdown()


def test_spans_and_metrics_reach_the_receiver(
    receiver: tuple[str, list[tuple[str, str | None, int]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, seen = receiver
    monkeypatch.setenv("NS_TELEMETRY_EXPORTER", "otlp")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", base)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "x-scope=tenant-a")
    monkeypatch.setattr(telemetry, "_azure_exporters", _refuse)
    _emit(configure_telemetry(_DEV, azure_monitor_connection_string="InstrumentationKey=unused"))
    assert {path for path, _, _ in seen} == {"/v1/traces", "/v1/metrics"}
    assert all(header == "tenant-a" and size > 0 for _, header, size in seen)


def _refuse(*_a: Any, **_k: Any) -> NoReturn:
    raise AssertionError("not expected")


def test_construction_opens_no_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, _refuse)
    monkeypatch.setattr(socket, "getaddrinfo", _refuse)
    exporters = telemetry.otlp_exporters(
        {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector.example:4318"}
    )
    assert len(exporters.metric_readers) == len(exporters.span_processors) == 1
    for processor in exporters.span_processors:
        processor.shutdown()


@pytest.mark.parametrize("exporter", ["otlp", "azure_monitor", "none"])
def test_local_never_exports(exporter: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telemetry, "_azure_exporters", _refuse)
    monkeypatch.setattr(telemetry, "otlp_exporters", _refuse)
    t = configure_telemetry(
        Settings(env="local"),
        azure_monitor_connection_string="InstrumentationKey=unused",
        environ={"NS_TELEMETRY_EXPORTER": exporter},
    )
    t.shutdown()


@pytest.mark.parametrize("exporter", [None, "", "azure_monitor"])
def test_default_keeps_the_azure_monitor_path(
    exporter: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    class _StopError(Exception):
        pass

    def fake(connection_string: str) -> NoReturn:
        calls.append(connection_string)
        raise _StopError

    monkeypatch.setattr(telemetry, "_azure_exporters", fake)
    monkeypatch.setattr(telemetry, "otlp_exporters", _refuse)
    environ = {} if exporter is None else {"NS_TELEMETRY_EXPORTER": exporter}
    with pytest.raises(_StopError):
        configure_telemetry(_DEV, azure_monitor_connection_string="cs", environ=environ)
    assert calls == ["cs"]


def test_none_exports_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telemetry, "_azure_exporters", _refuse)
    t = configure_telemetry(
        _DEV,
        azure_monitor_connection_string="cs",
        environ={"NS_TELEMETRY_EXPORTER": "none"},
    )
    t.shutdown()


@pytest.mark.parametrize(
    "environ",
    [
        {"NS_TELEMETRY_EXPORTER": "oltp-typo-canary"},
        {"NS_TELEMETRY_EXPORTER": "otlp"},
        {"NS_TELEMETRY_EXPORTER": "otlp", "OTEL_EXPORTER_OTLP_ENDPOINT": "collector:4318"},
        {
            "NS_TELEMETRY_EXPORTER": "otlp",
            "OTEL_EXPORTER_OTLP_ENDPOINT": "https://user:canary@collector.example",
        },
        {
            "NS_TELEMETRY_EXPORTER": "otlp",
            "OTEL_EXPORTER_OTLP_ENDPOINT": "https://collector.example?key=canary",
        },
        {
            "NS_TELEMETRY_EXPORTER": "otlp",
            "OTEL_EXPORTER_OTLP_ENDPOINT": "https://collector.example",
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "ftp://canary.example",
        },
    ],
)
def test_unusable_settings_stop_startup_without_echoing_values(environ: dict[str, str]) -> None:
    with pytest.raises(telemetry.TelemetryConfigError) as info:
        configure_telemetry(_DEV, environ=environ)
    assert "canary" not in str(info.value)


def test_signal_specific_endpoint_is_used_as_given() -> None:
    env = {"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "https://t.example/custom"}
    assert telemetry._otlp_url(env, "TRACES") == "https://t.example/custom"  # pyright: ignore[reportPrivateUsage]
