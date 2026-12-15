"""Discovery of connector descriptors and per-kind bindings by entry point (PRP-117).

Fail closed: an entry whose name differs from the object's ``kind``, a name declared twice, or an
object of the wrong type is refused (a reason code is recorded, the object is never used). One
broken package never stops the others. A binding that is missing or fails to import is recorded
as ``binding_unavailable`` and its kind runs with the default create-only sink.

Entry points are read from installed metadata at call time; nothing here lists a connector.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from importlib.metadata import EntryPoint, entry_points
from typing import Final

from neurosphere_connector import ConnectorBinding, ConnectorDescriptor

from neurosphere_workers.connector_runner.reasons import BINDING_UNAVAILABLE

__all__ = [
    "BINDING_GROUP",
    "DESCRIPTOR_GROUP",
    "BindingDiscovery",
    "DescriptorDiscovery",
    "discover_bindings",
    "discover_descriptors",
]

DESCRIPTOR_GROUP: Final = "neurosphere.connectors"
BINDING_GROUP: Final = "neurosphere.connector_bindings"
_log = logging.getLogger("neurosphere.workers.connector_runner")


@dataclass(frozen=True)
class DescriptorDiscovery:
    """``refused`` maps an entry name to a reason code; refused kinds are absent from ``found``."""

    found: Mapping[str, ConnectorDescriptor]
    refused: Mapping[str, str] = field(default_factory=dict[str, str])


@dataclass(frozen=True)
class BindingDiscovery:
    """``unavailable`` maps a kind to ``binding_unavailable`` or another refusal code."""

    found: Mapping[str, ConnectorBinding]
    unavailable: Mapping[str, str] = field(default_factory=dict[str, str])


def _entries(group: str, source: Iterable[EntryPoint] | None) -> list[EntryPoint]:
    return list(source) if source is not None else list(entry_points(group=group))


def _duplicates(entries: list[EntryPoint]) -> set[str]:
    return {name for name, count in Counter(e.name for e in entries).items() if count > 1}


def _warn(event: str, name: str, reason: str) -> None:
    # Entry name and a code only: never the import error text or a module path.
    _log.warning(
        "connector entry point refused",
        extra={"event": event, "connector_kind": name, "reason": reason},
    )


def _module_is_missing(exc: Exception, entry: EntryPoint) -> bool:
    """True when the entry point's OWN module (or a parent package) does not exist.

    A dependency missing inside an existing module has another ``ModuleNotFoundError.name`` and
    stays a warning.
    """
    if not isinstance(exc, ModuleNotFoundError) or not exc.name:
        return False
    target = entry.module
    return target == exc.name or target.startswith(exc.name + ".")


def discover_descriptors(source: Iterable[EntryPoint] | None = None) -> DescriptorDiscovery:
    entries = _entries(DESCRIPTOR_GROUP, source)
    duplicated = _duplicates(entries)
    found: dict[str, ConnectorDescriptor] = {}
    refused: dict[str, str] = {}
    for entry in entries:
        name = entry.name
        if name in duplicated:
            refused[name] = "descriptor_duplicate_kind"
            continue
        try:
            obj = entry.load()
        except Exception:
            refused[name] = "descriptor_import_failed"
            continue
        if not isinstance(obj, ConnectorDescriptor):
            refused[name] = "descriptor_invalid"
        elif obj.kind != name:
            refused[name] = "descriptor_kind_mismatch"
        else:
            found[name] = obj
    for name, reason in refused.items():
        _warn("worker.connector_runner_descriptor_refused", name, reason)
    return DescriptorDiscovery(found=found, refused=refused)


def discover_bindings(source: Iterable[EntryPoint] | None = None) -> BindingDiscovery:
    entries = _entries(BINDING_GROUP, source)
    duplicated = _duplicates(entries)
    found: dict[str, ConnectorBinding] = {}
    unavailable: dict[str, str] = {}
    quiet: set[str] = set()
    for entry in entries:
        name = entry.name
        if name in duplicated:
            unavailable[name] = "binding_duplicate_kind"
            continue
        try:
            obj = entry.load()
        except Exception as exc:  # a module not written yet, or a broken import
            unavailable[name] = BINDING_UNAVAILABLE
            if _module_is_missing(exc, entry):
                quiet.add(name)  # expected for a connector whose binding is still to come
            continue
        if not isinstance(obj, ConnectorBinding):
            unavailable[name] = "binding_invalid"
        elif obj.kind != name:
            unavailable[name] = "binding_kind_mismatch"
        else:
            found[name] = obj
    for name, reason in unavailable.items():
        if name not in quiet:
            _warn("worker.connector_runner_binding_refused", name, reason)
    return BindingDiscovery(found=found, unavailable=unavailable)
