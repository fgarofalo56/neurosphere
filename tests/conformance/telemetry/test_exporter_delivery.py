"""Conformance of a ``TelemetryExporterFactory``: both signals reach an OTLP/HTTP receiver.

The receiver is in process on loopback. A factory that drops a signal must fail the check.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from neurosphere_core.cloud.profile import CloudName
from neurosphere_core.cloud.settings import Settings
from neurosphere_core.observability import telemetry
from neurosphere_core.platform.ports import TelemetryExporters

Factory = Callable[[Mapping[str, str]], TelemetryExporters]


@pytest.fixture
def receiver() -> Iterator[tuple[str, list[str]]]:
    paths: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["content-length"]))
            paths.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, format: str, *args: Any) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", paths
    finally:
        server.shutdown()
        server.server_close()


def check_delivers_both_signals(factory: Factory, base: str, paths: list[str]) -> None:
    exporters = factory({"OTEL_EXPORTER_OTLP_ENDPOINT": base})
    built = telemetry.configure_telemetry(
        Settings(env="dev", cloud=CloudName.COMMERCIAL),
        environ={"NS_TELEMETRY_EXPORTER": "none"},
        metric_readers=exporters.metric_readers,
        span_processors=exporters.span_processors,
    )
    built.slo.record_api_request(route="/x", method="GET", status_code=200, duration_ms=1.0)
    with built.tracer("x").start_as_current_span("op"):
        pass
    built.shutdown()
    assert set(paths) == {"/v1/traces", "/v1/metrics"}, sorted(set(paths))


def test_otlp_factory_delivers_both_signals(receiver: tuple[str, list[str]]) -> None:
    check_delivers_both_signals(telemetry.otlp_exporters, *receiver)


def test_the_check_fails_a_factory_that_drops_traces(receiver: tuple[str, list[str]]) -> None:
    def broken(environ: Mapping[str, str]) -> TelemetryExporters:
        return TelemetryExporters(metric_readers=telemetry.otlp_exporters(environ).metric_readers)

    with pytest.raises(AssertionError):
        check_delivers_both_signals(broken, *receiver)
