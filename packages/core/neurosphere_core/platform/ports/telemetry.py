"""Telemetry exporter port: supplies readers and processors to ``configure_telemetry``."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from opentelemetry.sdk.metrics.export import MetricReader
from opentelemetry.sdk.trace import SpanProcessor

from neurosphere_core.cloud.settings import Settings

__all__ = ["TelemetryExporterFactory", "TelemetryExporters"]


@dataclass(frozen=True)
class TelemetryExporters:
    metric_readers: Sequence[MetricReader] = ()
    span_processors: Sequence[SpanProcessor] = ()


@runtime_checkable
class TelemetryExporterFactory(Protocol):
    def __call__(self, settings: Settings) -> TelemetryExporters | None:
        """Return exporters for ``settings``, or ``None`` when none are configured."""
        ...
