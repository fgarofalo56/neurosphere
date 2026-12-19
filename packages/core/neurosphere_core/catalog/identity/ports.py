"""Ports between the identity connector and the identity projection (PRP-118 clarification 7).

The worker projection implements both and hands them to the connector through PRP-117's binding
hook (``RunContext.extras``). The connector never holds a store client: it asks the target source
which identities to read and gives each outcome to the sink.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol, runtime_checkable

from neurosphere_core.catalog.identity.observations import IdentityObservation

__all__ = [
    "EXTRA_IDENTITY_SINK",
    "EXTRA_IDENTITY_TARGETS",
    "MAX_TARGETS_PER_RUN",
    "IdentityObservationSink",
    "IdentityTarget",
    "IdentityTargetSource",
]

#: ``RunContext.extras`` keys the identity binding fills.
EXTRA_IDENTITY_TARGETS: Final = "identity_targets"
EXTRA_IDENTITY_SINK: Final = "identity_sink"
#: Identities read per run; the rest wait for the next run (they stay ``not_collected``).
MAX_TARGETS_PER_RUN: Final = 200


@dataclass(frozen=True, slots=True)
class IdentityTarget:
    """One in-scope run-as identity to collect for. No display name is carried."""

    identity_id: str
    identity_kind: str
    client_id: str | None
    resource_id: str | None


@runtime_checkable
class IdentityTargetSource(Protocol):
    async def targets(self) -> Sequence[IdentityTarget]:
        """Run-as identities in the worker's derived scope, at most ``MAX_TARGETS_PER_RUN``."""
        ...


@runtime_checkable
class IdentityObservationSink(Protocol):
    async def record(self, observation: IdentityObservation) -> None:
        """Write one identity's outcome: edges, ended entitlements and collection state."""
        ...
