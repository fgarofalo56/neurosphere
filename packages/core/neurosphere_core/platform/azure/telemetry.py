"""The Azure Monitor exporters ``configure_telemetry`` attaches on Azure (moved by PRP-95)."""

from __future__ import annotations

from azure.monitor.opentelemetry.exporter import (
    AzureMonitorMetricExporter,
    AzureMonitorTraceExporter,
)
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.trace.export import BatchSpanProcessor

__all__ = ["azure_monitor_exporters"]


def azure_monitor_exporters(
    connection_string: str,
) -> tuple[PeriodicExportingMetricReader, BatchSpanProcessor]:
    return (
        PeriodicExportingMetricReader(
            AzureMonitorMetricExporter(connection_string=connection_string)
        ),
        BatchSpanProcessor(AzureMonitorTraceExporter(connection_string=connection_string)),
    )
