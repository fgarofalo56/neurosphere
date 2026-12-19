"""Label coverage: is the customer-label layer connected, partial or not connected (PRP-120).

States are per system and conservative:

* ``not_connected``: no enabled config, never a successful run, a scaffold, or the system's labels
  are not supported on this cloud. The answer still comes from NeuroSphere's own values.
* ``partial``: a config ran before but its last run failed, was rate limited, was truncated, or
  the runner stopped reporting (stale).
* ``connected``: the last run was healthy and complete.

``assets_matched`` counts in-scope assets that hold at least one label of the system out of
``assets_in_scope``. Not every asset is in a customer catalog, so an unmatched asset does not make
a system partial by itself. Nothing here says the data is "classified correctly" or "compliant".
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Final, Literal

from pydantic import BaseModel, ConfigDict

from neurosphere_core.catalog.labels.ports import SystemConnection
from neurosphere_core.catalog.labels.precedence import EffectiveSensitivity

if TYPE_CHECKING:
    from neurosphere_contracts.catalog.v1.grounding_source import GroundingSource

__all__ = [
    "LABEL_SYSTEMS",
    "LabelCoverage",
    "LabelState",
    "SystemCoverage",
    "build_coverage",
    "system_state",
]

LabelState = Literal["connected", "partial", "not_connected"]
LABEL_SYSTEMS: Final = ("purview", "unity_catalog")
#: Retirement date shown wherever Purview data governance is named (owner decision 2026-12-18).
PURVIEW_END_OF_SUPPORT: Final = "2027-11-12"
_NOT_RUNNING: Final = frozenset(
    {"not_configured", "not_built", "disabled", "awaiting_first_run", "idle"}
)
_LIMITATIONS: Final = {
    "purview": ("retiring", "sensitivity_label_field_unverified"),
    "unity_catalog": (),
}


class SystemCoverage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    system: str
    state: LabelState
    reason: str | None = None
    assets_matched: int = 0
    assets_in_scope: int = 0
    unmapped_labels: int = 0
    last_success: datetime | None = None
    limitations: tuple[str, ...] = ()
    end_of_support: str | None = None


class LabelCoverage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    systems: tuple[SystemCoverage, ...]

    @property
    def state(self) -> LabelState:
        """Overall: connected only when every system is; not_connected only when none is."""
        states = {s.state for s in self.systems}
        if not states or states == {"not_connected"}:
            return "not_connected"
        return "connected" if states == {"connected"} else "partial"


def system_state(
    system: str, connection: SystemConnection | None, cloud: str
) -> tuple[LabelState, str | None]:
    if system == "purview" and cloud == "government":
        return "not_connected", "labels_not_supported_in_government"
    if system == "unity_catalog" and cloud == "government":
        # PRP-121: Azure Databricks Government regions do not support Unity Catalog (the new
        # Government environment is Beta, no CUI): never "connected" there (issue 592).
        return "not_connected", "unity_catalog_not_supported_in_government"
    if connection is None or not connection.configured:
        return "not_connected", connection.reason if connection else "not_configured"
    if connection.run_state in _NOT_RUNNING or connection.last_success is None:
        return "not_connected", connection.reason or connection.run_state
    if connection.run_state == "healthy":
        return "connected", None
    return "partial", connection.reason or connection.run_state


def build_coverage(
    assets: Sequence[GroundingSource],
    effective: Iterable[EffectiveSensitivity],
    connections: Iterable[SystemConnection],
    cloud: str,
    *,
    systems: Sequence[str] = LABEL_SYSTEMS,
) -> LabelCoverage:
    by_system = {c.system: c for c in connections}
    unmapped_by_system: dict[str, set[str]] = {s: set() for s in systems}
    for value in effective:
        for key in value.unmapped_labels:
            unmapped_by_system.setdefault(key.split(":", 1)[0], set()).add(key)
    rows: list[SystemCoverage] = []
    for system in systems:
        matched = sum(
            1 for a in assets if any(lb.system == system for lb in (a.external_labels or []))
        )
        state, reason = system_state(system, by_system.get(system), cloud)
        conn = by_system.get(system)
        rows.append(
            SystemCoverage(
                system=system,
                state=state,
                reason=reason,
                assets_matched=matched,
                assets_in_scope=len(assets),
                unmapped_labels=len(unmapped_by_system.get(system, ())),
                last_success=conn.last_success if conn else None,
                limitations=_LIMITATIONS.get(system, ()),
                end_of_support=PURVIEW_END_OF_SUPPORT if system == "purview" else None,
            )
        )
    return LabelCoverage(systems=tuple(rows))
