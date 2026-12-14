"""Generic connector runner worker role (PRP-117 item 2). Wiring is item 3 (``build.py``)."""

from neurosphere_workers.connector_runner.context import BuiltRun, RunContextFactory, RunnerPorts
from neurosphere_workers.connector_runner.discovery import (
    BindingDiscovery,
    DescriptorDiscovery,
    discover_bindings,
    discover_descriptors,
)
from neurosphere_workers.connector_runner.egress import EgressGuardedTransport, build_http_client
from neurosphere_workers.connector_runner.pseudonym import HmacPseudonymizer
from neurosphere_workers.connector_runner.reasons import EgressRefusedError, reason_of
from neurosphere_workers.connector_runner.runner import NON_ESTATE_KINDS, ConnectorRunner
from neurosphere_workers.connector_runner.settings import RunnerSettings

__all__ = [
    "NON_ESTATE_KINDS",
    "BindingDiscovery",
    "BuiltRun",
    "ConnectorRunner",
    "DescriptorDiscovery",
    "EgressGuardedTransport",
    "EgressRefusedError",
    "HmacPseudonymizer",
    "RunContextFactory",
    "RunnerPorts",
    "RunnerSettings",
    "build_http_client",
    "discover_bindings",
    "discover_descriptors",
    "reason_of",
]
