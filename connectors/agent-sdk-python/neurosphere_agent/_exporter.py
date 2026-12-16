"""``SpanExporter`` that posts redacted OTLP/JSON to the ingest edge.

``BatchSpanProcessor`` calls ``export`` from its own worker thread, synchronously; the HTTP work
runs on the ``EdgeClient`` loop thread. Spans are converted with ``readable_spans_to_otlp`` and
cleaned with ``clean_outgoing``: prompt and response bodies and tool call arguments and results
never leave the process in a span, and what was dropped is counted by field name. Failures are
logged by reason code only.
"""

from __future__ import annotations

import json
import logging
import threading
from collections import Counter
from collections.abc import Sequence

from neurosphere_connector_otel_generic.convert import readable_spans_to_otlp
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

from neurosphere_agent._client import EdgeClient, traces_path
from neurosphere_agent._outgoing import clean_outgoing

__all__ = ["AgentSpanExporter"]

_log = logging.getLogger("neurosphere_agent")


class AgentSpanExporter(SpanExporter):
    def __init__(self, client: EdgeClient) -> None:
        self._client = client
        self._lock = threading.Lock()
        self._dropped: Counter[str] = Counter()
        self._closed = False

    @property
    def dropped(self) -> dict[str, int]:
        """Body fields removed before sending, by normalized field name."""
        with self._lock:
            return dict(self._dropped)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        if self._closed:
            return SpanExportResult.FAILURE
        try:
            document, counts = clean_outgoing(readable_spans_to_otlp(spans))
        except Exception:
            _log.warning("span export failed", extra={"code": "internal_error"})
            return SpanExportResult.FAILURE
        if counts:
            with self._lock:
                self._dropped.update(counts)
            _log.info("dropped content fields", extra={"count": sum(counts.values())})
        outcome = self._client.post(
            traces_path(), json.dumps(document).encode("utf-8"), "application/json"
        )
        if outcome.ok:
            return SpanExportResult.SUCCESS
        _log.warning("span export failed", extra={"code": outcome.reason})
        return SpanExportResult.FAILURE

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return True  # export is synchronous: nothing is buffered here

    def shutdown(self) -> None:
        self._closed = True
