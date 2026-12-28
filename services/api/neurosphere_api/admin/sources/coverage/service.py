"""Coverage plane, descriptor discovery and the merge (PRP-117 item 4).

The plane is installed on ``app.state.estate_coverage`` by the ``admin_coverage`` builder. The read
takes the caller's server-derived scope only: the customer id comes from it, never from the
request.

Rows are driven by the customer's ACTIVE connector configs plus the installed descriptors, never
by status documents alone (a status of a retired or deleted config is not listed; a config the
worker has not run yet is ``awaiting_first_run``). A run state whose ``last_run_at`` is older than
the allowed age is shown as ``stale`` (reason ``connector_runner_not_reporting``): a dead worker
never leaves ``healthy`` on screen. Static states (``not_built``, ``idle``) are written once and
never go stale. The interval is computed here from the descriptor and the config, without
importing the worker's runner package.

Descriptors are read from the ``neurosphere.connectors`` entry point group with the SDK alone. One
broken package is skipped with a reason code logged and never breaks the route. The four shipped
kinds and ``otel`` are not estate connectors and never appear.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from importlib.metadata import EntryPoint, entry_points
from types import MappingProxyType
from typing import Final

from fastapi import FastAPI, Request
from neurosphere_connector import ConnectorDescriptor
from neurosphere_connector.descriptor import MAX_INTERVAL_SECONDS
from neurosphere_core.admin.estate import MAX_LIST, ConnectorStatus, ConnectorStatusRepository
from neurosphere_core.errors import DependencyTransientError, NeuroSphereError

from neurosphere_api.admin.sources.coverage.models import (
    MAX_ENTRIES,
    CoverageEntry,
    CoveragePage,
    CoverageState,
)

__all__ = [
    "DESCRIPTOR_GROUP",
    "NOT_ESTATE_KINDS",
    "NOT_INSTALLED",
    "NOT_REPORTING",
    "STATE_ATTRIBUTE",
    "ConfigLister",
    "CoverageConfig",
    "CoveragePlane",
    "allowed_age",
    "configure_coverage",
    "discover_descriptors",
    "get_plane",
    "installed_descriptors",
    "read_coverage",
]

STATE_ATTRIBUTE: Final = "estate_coverage"
DESCRIPTOR_GROUP: Final = "neurosphere.connectors"
NOT_REPORTING: Final = "connector_runner_not_reporting"
NOT_INSTALLED: Final = "connector_not_installed"
CONFIG_STORE_UNAVAILABLE: Final = "connector_config_store_unavailable"
_UNCONFIGURED: Final = "admin_coverage_unconfigured"
#: Kinds with their own roles and status (clarification 15); never listed here.
NOT_ESTATE_KINDS: Final = frozenset(
    {"gateway_poll", "foundry_discovery", "billing_export", "azure_monitor_ai", "otel"}
)
_RUN_STATES: Final = frozenset({"healthy", "degraded", "rate_limited", "failing"})
#: Covers the runner's one hour backoff cap with room to spare.
_MIN_ALLOWED_AGE: Final = timedelta(hours=2)
_AGE_FACTOR: Final = 3
_FALLBACK_INTERVAL_SECONDS: Final = 3600
_log = logging.getLogger("neurosphere_api.admin.coverage")


@dataclass(frozen=True)
class CoverageConfig:
    """What the coverage page needs from one stored connector config."""

    config_id: str
    kind: str
    enabled: bool
    interval_seconds: int | None = None


ConfigLister = Callable[[str], Awaitable[Sequence[CoverageConfig]]]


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


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class CoveragePlane:
    """What the route needs: the status store, the config lister, descriptors and a clock."""

    statuses: ConnectorStatusRepository
    configs: ConfigLister
    descriptors: Callable[[], Mapping[str, ConnectorDescriptor]] = field(
        default=installed_descriptors
    )
    clock: Callable[[], datetime] = field(default=_utc_now)


def configure_coverage(app: FastAPI, plane: CoveragePlane | None) -> None:
    setattr(app.state, STATE_ATTRIBUTE, plane)


def get_plane(request: Request) -> CoveragePlane:
    plane = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if not isinstance(plane, CoveragePlane):
        raise DependencyTransientError("coverage is not configured", reason=_UNCONFIGURED)
    return plane


def allowed_age(config: CoverageConfig, descriptor: ConnectorDescriptor | None) -> timedelta:
    """3 x the effective interval, never less than two hours (the runner's backoff cap is 1 h)."""
    if descriptor is None:
        interval = _FALLBACK_INTERVAL_SECONDS
    else:
        chosen = config.interval_seconds
        interval = chosen if chosen is not None else descriptor.default_interval_seconds
        interval = max(descriptor.min_interval_seconds, min(interval, MAX_INTERVAL_SECONDS))
    return max(_MIN_ALLOWED_AGE, timedelta(seconds=_AGE_FACTOR * interval))


def _entry(
    kind: str,
    display_name: str,
    config_id: str | None,
    state: CoverageState,
    *,
    descriptor: ConnectorDescriptor | None,
    status: ConnectorStatus | None = None,
    reason: str | None = None,
) -> CoverageEntry:
    verification = (status.verification_file if status is not None else "") or (
        descriptor.verification_file if descriptor is not None else ""
    )
    return CoverageEntry(
        connector_kind=kind,
        display_name=display_name,
        config_id=config_id,
        state=state,
        reason=reason,
        not_built_reason=(
            descriptor.not_built_reason
            if descriptor is not None
            else (status.not_built_reason if status is not None else None)
        ),
        coverage_expected=status.coverage_expected if status is not None else None,
        coverage_answered=status.coverage_answered if status is not None else None,
        freshness_lag_ms=status.freshness_lag_ms if status is not None else None,
        last_run_at=status.last_run_at if status is not None else None,
        last_success_at=status.last_success_at if status is not None else None,
        verification_file=verification or None,
    )


def _config_row(
    config: CoverageConfig,
    descriptor: ConnectorDescriptor | None,
    status: ConnectorStatus | None,
    now: datetime,
) -> CoverageEntry:
    name = (
        descriptor.display_name
        if descriptor is not None
        else (status.display_name if status is not None else config.kind)
    )
    missing = NOT_INSTALLED if descriptor is None else None
    if not config.enabled:
        # Keep last run and last success, drop coverage and freshness: nothing is running.
        row = _entry(config.kind, name, config.config_id, "disabled", descriptor=descriptor)
        if status is not None:
            row = row.model_copy(
                update={
                    "last_run_at": status.last_run_at,
                    "last_success_at": status.last_success_at,
                }
            )
        return row
    if status is None:
        return _entry(
            config.kind,
            name,
            config.config_id,
            "awaiting_first_run",
            descriptor=descriptor,
            reason=missing,
        )
    state: CoverageState = status.state
    reason = status.reason or missing
    last_run = status.last_run_at
    # A run state with no run time cannot be shown as current.
    if state in _RUN_STATES and (
        last_run is None or now - last_run > allowed_age(config, descriptor)
    ):
        state, reason = "stale", NOT_REPORTING
    return _entry(
        config.kind,
        name,
        config.config_id,
        state,
        descriptor=descriptor,
        status=status,
        reason=reason,
    )


async def _configs(plane: CoveragePlane, customer_id: str) -> Sequence[CoverageConfig]:
    try:
        return await plane.configs(customer_id)
    except NeuroSphereError:
        raise
    except Exception as exc:  # never fall back to statuses alone
        raise DependencyTransientError(
            "connector configurations are unavailable", reason=CONFIG_STORE_UNAVAILABLE
        ) from exc


async def read_coverage(plane: CoveragePlane, customer_id: str) -> CoveragePage:
    """Active configs and installed descriptors, merged with the customer's status documents."""
    descriptors = plane.descriptors()
    configs = [c for c in await _configs(plane, customer_id) if c.kind not in NOT_ESTATE_KINDS]
    stored = {s.config_id: s for s in await plane.statuses.list(customer_id, limit=MAX_LIST)}
    now = plane.clock()
    entries = [
        _config_row(c, descriptors.get(c.kind), stored.get(c.config_id), now) for c in configs
    ]
    configured = {c.kind for c in configs}
    for kind, descriptor in descriptors.items():
        if kind in configured or kind in NOT_ESTATE_KINDS:
            continue
        built = descriptor.status == "built"
        entries.append(
            _entry(
                kind,
                descriptor.display_name,
                None,
                "not_configured" if built else "not_built",
                descriptor=descriptor,
            )
        )
    entries.sort(key=lambda e: (e.connector_kind, e.config_id or ""))
    return CoveragePage(items=entries[:MAX_ENTRIES], truncated=len(entries) > MAX_ENTRIES)
