"""The one installed runtime (leaf module shared by the package and its sub-packages).

``init`` and ``shutdown`` replace it; everything else reads it with ``current_runtime``.
It lives here so a sub-package never has to import the package that contains it.
"""

from __future__ import annotations

import threading

from opentelemetry.sdk.trace import TracerProvider

from neurosphere_agent._client import EdgeClient
from neurosphere_agent._exporter import AgentSpanExporter

__all__ = ["Runtime", "current_runtime", "replace_runtime", "runtime_lock"]


class Runtime:
    def __init__(
        self,
        agent_id: str | None,
        client: EdgeClient,
        provider: TracerProvider,
        exporter: AgentSpanExporter,
    ) -> None:
        self.agent_id = agent_id
        self.client = client
        self.provider = provider
        self.exporter = exporter
        self.tracer = provider.get_tracer("neurosphere_agent")


#: Held by ``init`` and ``shutdown`` while they replace the runtime.
runtime_lock = threading.Lock()
_runtime: Runtime | None = None


def current_runtime() -> Runtime | None:
    return _runtime


def replace_runtime(runtime: Runtime | None) -> Runtime | None:
    """Install ``runtime`` and return the previous one. Call with ``runtime_lock`` held."""
    global _runtime
    previous, _runtime = _runtime, runtime
    return previous
