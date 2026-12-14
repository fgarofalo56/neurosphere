"""Coverage plane, descriptor discovery and the merge (PRP-117 item 4).

The plane is installed on ``app.state.estate_coverage`` by the ``admin_coverage`` builder. The read
takes the caller's server-derived scope only: the customer id comes from it, never from the
request.

Descriptors are read from the ``neurosphere.connectors`` entry point group with the SDK alone;
the worker's runner package is never imported here. One broken package (an import error, a wrong
object, a name that differs from its ``kind``) is skipped with a reason code logged and never
breaks the route.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from importlib.metadata import EntryPoint, entry_points
from types import MappingProxyType
from typing import Final

from fastapi import FastAPI, Request
from neurosphere_connector import ConnectorDescriptor
from neurosphere_core.admin.estate import MAX_LIST, ConnectorStatus, ConnectorStatusRepository
from neurosphere_core.errors import DependencyTransientError

from neurosphere_api.admin.sources.coverage.models import (
    MAX_ENTRIES,
    CoverageEntry,
    CoveragePage,
)

__all__ = [
    "DESCRIPTOR_GROUP",
    "STATE_ATTRIBUTE",
    "CoveragePlane",
    "configure_coverage",
    "discover_descriptors",
    "get_plane",
    "installed_descriptors",
    "read_coverage",
]

STATE_ATTRIBUTE: Final = "estate_coverage"
DESCRIPTOR_GROUP: Final = "neurosphere.connectors"
_UNCONFIGURED: Final = "admin_coverage_unconfigured"
_log = logging.getLogger("neurosphere_api.admin.coverage")


def discover_descriptors(
    source: Iterable[EntryPoint] | None = None,
) -> Mapping[str, ConnectorDescriptor]:
    """Every loadable descriptor by kind; a package that fails is skipped (reason code logged)."""
    entries = list(source) if source is not None else list(entry_points(group=DESCRIPTOR_GROUP))
    found: dict[str, ConnectorDescriptor] = {}
    for entry in entries:
        reason = None
        try:
            obj = entry.load()
        except Exception:  # a broken connector package never breaks the route
            reason = "descriptor_import_failed"
        else:
            if not isinstance(obj, ConnectorDescriptor):
                reason = "descriptor_invalid"
            elif obj.kind != entry.name:
                reason = "descriptor_kind_mismatch"
            elif entry.name in found:
                reason = "descriptor_duplicate_kind"
            else:
                found[entry.name] = obj
        if reason is not None:
            _log.warning(
                "connector descriptor skipped",
                extra={"event": "api.coverage_descriptor_skipped", "reason": reason},
            )
    return MappingProxyType(found)


@functools.lru_cache(maxsize=1)
def installed_descriptors() -> Mapping[str, ConnectorDescriptor]:
    """The installed descriptors, read once per process (installed metadata does not change)."""
    return discover_descriptors()


@dataclass(frozen=True)
class CoveragePlane:
    """What the route needs: the status store and a descriptor loader."""

    statuses: ConnectorStatusRepository
    descriptors: Callable[[], Mapping[str, ConnectorDescriptor]] = field(
        default=installed_descriptors
    )


def configure_coverage(app: FastAPI, plane: CoveragePlane | None) -> None:
    setattr(app.state, STATE_ATTRIBUTE, plane)


def get_plane(request: Request) -> CoveragePlane:
    plane = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if not isinstance(plane, CoveragePlane):
        raise DependencyTransientError("coverage is not configured", reason=_UNCONFIGURED)
    return plane


def _from_status(status: ConnectorStatus, descriptor: ConnectorDescriptor | None) -> CoverageEntry:
    verification = status.verification_file or (
        descriptor.verification_file if descriptor is not None else ""
    )
    return CoverageEntry(
        connector_kind=status.connector_kind,
        display_name=descriptor.display_name if descriptor is not None else status.display_name,
        config_id=status.config_id,
        state=status.state,
        reason=status.reason,
        not_built_reason=status.not_built_reason,
        coverage_expected=status.coverage_expected,
        coverage_answered=status.coverage_answered,
        freshness_lag_ms=status.freshness_lag_ms,
        last_run_at=status.last_run_at,
        last_success_at=status.last_success_at,
        verification_file=verification or None,
    )


def _from_descriptor(descriptor: ConnectorDescriptor) -> CoverageEntry:
    return CoverageEntry(
        connector_kind=descriptor.kind,
        display_name=descriptor.display_name,
        config_id=None,
        state="not_configured",
        reason=None,
        not_built_reason=descriptor.not_built_reason,
        coverage_expected=None,
        coverage_answered=None,
        freshness_lag_ms=None,
        last_run_at=None,
        last_success_at=None,
        verification_file=descriptor.verification_file,
    )


async def read_coverage(plane: CoveragePlane, customer_id: str) -> CoveragePage:
    """Every installed descriptor merged with the customer's stored status documents."""
    descriptors = plane.descriptors()
    stored = await plane.statuses.list(customer_id, limit=MAX_LIST)
    entries = [_from_status(s, descriptors.get(s.connector_kind)) for s in stored]
    configured = {s.connector_kind for s in stored}
    entries.extend(_from_descriptor(d) for k, d in descriptors.items() if k not in configured)
    entries.sort(key=lambda e: (e.connector_kind, e.config_id or ""))
    return CoveragePage(
        items=entries[:MAX_ENTRIES],
        truncated=len(entries) > MAX_ENTRIES or len(stored) >= MAX_LIST,
    )
