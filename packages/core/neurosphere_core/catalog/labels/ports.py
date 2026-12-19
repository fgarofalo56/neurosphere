"""Ports of the label model (PRP-120).

The worker projection implements the target source and the sink and hands them to a label
connector through PRP-117's binding hook (``RunContext.extras``). The connector never holds a
store client. The API and the access engine read mappings and connection state through the other
ports, so core imports no store, no connector and no vendor package.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Final, Protocol, runtime_checkable

from neurosphere_core.catalog.labels.observations import LabelRun

if TYPE_CHECKING:
    from neurosphere_contracts.catalog.v1.grounding_source import GroundingSource
    from neurosphere_contracts.catalog.v1.label_mapping import LabelMapping

    from neurosphere_core.scope import IdentityScope

__all__ = [
    "EXTRA_LABEL_SINK",
    "EXTRA_LABEL_TARGETS",
    "MAX_TARGETS_PER_RUN",
    "InferredSensitivity",
    "InferredSensitivityReader",
    "LabelConnectionSource",
    "LabelMappingSource",
    "LabelObservationSink",
    "LabelTargetSource",
    "NoInference",
    "SystemConnection",
]

EXTRA_LABEL_TARGETS: Final = "label_targets"
EXTRA_LABEL_SINK: Final = "label_sink"
#: In-scope asset references handed to a connector per run.
MAX_TARGETS_PER_RUN: Final = 2000


@runtime_checkable
class LabelTargetSource(Protocol):
    async def targets(self) -> Sequence[str]:
        """Normalised ``resource_ref`` values of the in-scope grounding sources (bounded)."""
        ...


@runtime_checkable
class LabelObservationSink(Protocol):
    async def record(self, run: LabelRun) -> None:
        """Write one run: ``external_labels`` and verified lineage edges, never anything else."""
        ...


@dataclass(frozen=True, slots=True)
class InferredSensitivity:
    categories: frozenset[str] = frozenset()
    classification: str | None = None


@runtime_checkable
class InferredSensitivityReader(Protocol):
    """NeuroSphere's own inference for an asset (clarification 4)."""

    async def inferred(self, asset: GroundingSource) -> InferredSensitivity | None: ...


class NoInference:
    """The default: no inference source exists in the tree, so the tier is wired and empty."""

    async def inferred(self, asset: GroundingSource) -> InferredSensitivity | None:
        return None


@dataclass(frozen=True, slots=True)
class SystemConnection:
    """What the API knows about one label system's connector, from the coverage plane."""

    system: str
    #: A config for the system exists and is enabled.
    configured: bool = False
    #: Coverage state of the config: healthy, degraded, rate_limited, failing, stale,
    #: awaiting_first_run, disabled, not_configured, not_built, idle.
    run_state: str = "not_configured"
    last_success: datetime | None = None
    reason: str | None = None


@runtime_checkable
class LabelMappingSource(Protocol):
    async def mappings(self, scope: IdentityScope) -> Sequence[LabelMapping]:
        """Mappings of the scope's customer, restricted to the scope's allowed domains."""
        ...


@runtime_checkable
class LabelConnectionSource(Protocol):
    async def connections(self, scope: IdentityScope) -> Sequence[SystemConnection]: ...
