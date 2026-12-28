"""The JSON schema of a tool's arguments as the model sees it (issue 718).

Every model pass carries every tool definition, so their size is paid for again and again against
the deployment's tokens-per-minute limit. The generated schema of a ``StructuredQuery`` tool is
about 12,000 characters, much of it titles, contract prose written for maintainers and clauses
the tool always refuses. This module leaves those out.

It only changes what is advertised. ``ToolRegistry.invoke`` still validates a call against the
full argument model and the handler still applies its own rules.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, cast

from neurosphere_core.copilot.tools.args import ToolArgs

__all__ = ["model_parameters"]

_REF: Final = "$ref"
_REF_PREFIX: Final = "#/$defs/"
#: Keywords whose value maps a name to a schema: the names are data, never schema keywords.
_NAME_MAPS: Final = frozenset({"properties", "$defs"})
#: Keywords whose value is literal data and is copied as is.
_LITERALS: Final = frozenset({"default", "const", "enum", "examples", "required"})


def _without_titles(node: Any) -> Any:
    if isinstance(node, list):
        return [_without_titles(item) for item in cast("list[Any]", node)]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in cast("dict[str, Any]", node).items():
        if key == "title":
            continue
        if key in _LITERALS:
            out[key] = value
        elif key in _NAME_MAPS:
            out[key] = {name: _without_titles(sub) for name, sub in value.items()}
        else:
            out[key] = _without_titles(value)
    return out


def _refs(node: Any) -> set[str]:
    if isinstance(node, list):
        return {ref for item in cast("list[Any]", node) for ref in _refs(item)}
    if not isinstance(node, dict):
        return set()
    found: set[str] = set()
    for key, value in cast("dict[str, Any]", node).items():
        if key == _REF and isinstance(value, str):
            found.add(value.removeprefix(_REF_PREFIX))
        else:
            found |= _refs(value)
    return found


def _reachable(root: Mapping[str, Any], defs: Mapping[str, Any]) -> set[str]:
    seen: set[str] = set()
    todo = _refs({k: v for k, v in root.items() if k != "$defs"})
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo |= _refs(defs[name]) - seen
    return seen


def model_parameters(args_model: type[ToolArgs]) -> dict[str, Any]:
    """The argument schema to offer the model: no titles, no contract prose, no refused clauses."""
    schema = cast("dict[str, Any]", _without_titles(args_model.model_json_schema()))
    schema.pop("description", None)
    defs = cast("dict[str, dict[str, Any]]", schema.pop("$defs", {}))
    for definition in defs.values():
        definition.pop("description", None)
    query = defs.get("StructuredQuery")
    if query is not None:
        for name in args_model.refused_query_fields:
            query["properties"].pop(name, None)
    refused = {_REF_PREFIX + name for name in args_model.refused_filters}
    if refused and "Filter" in defs:
        defs["Filter"]["anyOf"] = [
            option for option in defs["Filter"]["anyOf"] if option.get(_REF) not in refused
        ]
    kept = _reachable(schema, defs)
    if kept:
        schema["$defs"] = {name: defs[name] for name in defs if name in kept}
    return schema
