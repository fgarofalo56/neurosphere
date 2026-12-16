"""The content drop every outgoing span and event passes.

``redact_outgoing`` (generic OTel connector) removes prompt and response bodies. Tool call
arguments and results are content too, so this module also removes the two OpenTelemetry GenAI
attributes that carry them (names recorded in docs/runbooks/interaction-audit.md). Only names and
counts are returned, never a value.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Final

from neurosphere_connector_otel_generic.convert import redact_outgoing

__all__ = ["TOOL_CONTENT_FIELDS", "clean_outgoing"]

TOOL_CONTENT_FIELDS: Final = frozenset({"gen_ai.tool.call.arguments", "gen_ai.tool.call.result"})


def _tool_field(name: Any) -> str | None:
    normalized = name.strip().lower() if isinstance(name, str) else None
    return normalized if normalized in TOOL_CONTENT_FIELDS else None


def clean_outgoing(document: Any) -> tuple[Any, dict[str, int]]:
    """A copy of ``document`` without content fields, and the drop counts by field name.

    Handles mapping keys and OTLP attribute items (``{"key": name, "value": ...}``) at any depth.
    """
    clean, dropped = redact_outgoing(document)  # a fresh copy, so it can be edited in place
    counts: Counter[str] = Counter(dropped)
    stack: list[Any] = [clean]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key in list(node):
                name = _tool_field(key)
                if name is not None:
                    counts[name] += 1
                    del node[key]
            stack.extend(node.values())
        elif isinstance(node, list):
            kept: list[Any] = []
            for item in node:
                is_attribute = isinstance(item, dict) and "value" in item
                name = _tool_field(item.get("key")) if is_attribute else None
                if name is not None:
                    counts[name] += 1
                else:
                    kept.append(item)
            node[:] = kept
            stack.extend(kept)
    return clean, dict(counts)
