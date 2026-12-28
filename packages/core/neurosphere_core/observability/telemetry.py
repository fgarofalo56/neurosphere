"""Tracer and meter provider setup. No exporters unless explicitly configured; none in local.

``NS_TELEMETRY_EXPORTER`` selects what a non-local process exports to:

* ``azure_monitor`` (default, also when unset): Azure Monitor, only with a connection string;
* ``otlp``: OTLP over HTTP to ``OTEL_EXPORTER_OTLP_ENDPOINT`` (a base URL; ``/v1/traces`` and
  ``/v1/metrics`` are appended) or the signal-specific ``..._TRACES_ENDPOINT`` and
  ``..._METRICS_ENDPOINT`` (used as given). Headers come only from ``OTEL_EXPORTER_OTLP_HEADERS``,
  which the OpenTelemetry SDK reads itself;
* ``none``: nothing is exported.

Any other value, and ``otlp`` without a usable endpoint, stops startup: telemetry that silently
goes nowhere is worse. Errors name the variable, never its value. Building the exporters opens no
connection.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Tracer

from neurosphere_core.cloud.settings import Settings
from neurosphere_core.observability.metrics import SloMetrics

if TYPE_CHECKING:
    from neurosphere_core.platform.ports.telemetry import TelemetryExporters

EXPORTER_SETTING: Final = "NS_TELEMETRY_EXPORTER"
OTLP_ENDPOINT: Final = "OTEL_EXPORTER_OTLP_ENDPOINT"
_SIGNALS: Final = ("TRACES", "METRICS")


@dataclass(frozen=True)
class Telemetry:
    """Providers are returned, never installed globally, so tests and services stay isolated."""

    tracer_provider: TracerProvider
    meter_provider: MeterProvider
    slo: SloMetrics

    def tracer(self, name: str) -> Tracer:
        return self.tracer_provider.get_tracer(name)

    def shutdown(self) -> None:
        self.tracer_provider.shutdown()
        self.meter_provider.shutdown()


def _azure_exporters(
    connection_string: str,
) -> tuple[PeriodicExportingMetricReader, BatchSpanProcessor]:
    # Lazy import: the Azure exporter is only loaded when explicitly configured.
    from neurosphere_core.platform.azure.telemetry import azure_monitor_exporters

    return azure_monitor_exporters(connection_string)


class TelemetryConfigError(ValueError):
    """The telemetry settings are unusable. The message names variables, never values."""


def _exporter_name(environ: Mapping[str, str]) -> str:
    name = (environ.get(EXPORTER_SETTING) or "").strip().lower() or "azure_monitor"
    if name not in ("azure_monitor", "otlp", "none"):
        raise TelemetryConfigError(f"{EXPORTER_SETTING} must be azure_monitor, otlp or none")
    return name


def _otlp_url(environ: Mapping[str, str], signal: str) -> str:
    variable = f"OTEL_EXPORTER_OTLP_{signal}_ENDPOINT"
    url = (environ.get(variable) or "").strip()
    if not url:
        variable = OTLP_ENDPOINT
        base = (environ.get(variable) or "").strip()
        url = f"{base.rstrip('/')}/v1/{signal.lower()}" if base else ""
    if not url:
        raise TelemetryConfigError(f"{EXPORTER_SETTING}=otlp needs {OTLP_ENDPOINT}")
    # A credential belongs in OTEL_EXPORTER_OTLP_HEADERS, never in the URL.
    if not _usable_url(url):
        raise TelemetryConfigError(
            f"{variable} must be an http or https URL with no credentials, query or fragment"
        )
    return url


def _usable_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    return "@" not in parts.netloc and "?" not in url and "#" not in url


def otlp_exporters(environ: Mapping[str, str] | None = None) -> TelemetryExporters:
    """OTLP/HTTP readers and processors for the configured endpoints (no connection yet)."""
    env = os.environ if environ is None else environ
    traces, metrics = (_otlp_url(env, signal) for signal in _SIGNALS)
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    # Lazy: the ports package imports modules that import this one.
    from neurosphere_core.platform.ports.telemetry import TelemetryExporters

    return TelemetryExporters(
        metric_readers=(PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=metrics)),),
        span_processors=(BatchSpanProcessor(OTLPSpanExporter(endpoint=traces)),),
    )


def configure_telemetry(
    settings: Settings,
    *,
    service_name: str = "neurosphere",
    azure_monitor_connection_string: str | None = None,
    metric_readers: Sequence[MetricReader] = (),
    span_processors: Sequence[SpanProcessor] = (),
    environ: Mapping[str, str] | None = None,
) -> Telemetry:
    """Build providers.

    No exporter is attached when NS_ENV is local. Otherwise ``NS_TELEMETRY_EXPORTER`` chooses
    (module docstring); Azure Monitor, the default, needs a connection string. ``environ``
    defaults to the process environment. metric_readers/span_processors are for tests and custom
    sinks.
    """
    readers = list(metric_readers)
    processors = list(span_processors)
    env = os.environ if environ is None else environ
    exporter = _exporter_name(env)
    if settings.env != "local":
        if exporter == "otlp":
            otlp = otlp_exporters(env)
            readers.extend(otlp.metric_readers)
            processors.extend(otlp.span_processors)
        elif exporter == "azure_monitor" and azure_monitor_connection_string:
            reader, processor = _azure_exporters(azure_monitor_connection_string)
            readers.append(reader)
            processors.append(processor)

    resource = Resource.create({"service.name": service_name})
    tracer_provider = TracerProvider(resource=resource)
    for p in processors:
        tracer_provider.add_span_processor(p)
    meter_provider = MeterProvider(resource=resource, metric_readers=readers)
    return Telemetry(
        tracer_provider=tracer_provider,
        meter_provider=meter_provider,
        slo=SloMetrics(meter_provider.get_meter("neurosphere_core.slo")),
    )
