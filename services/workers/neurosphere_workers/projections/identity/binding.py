"""Runner binding for kind ``entra_identity`` (PRP-117 hook, PRP-118 clarification 7).

Declared in ``services/workers/pyproject.toml`` under ``neurosphere.connector_bindings``. The
runner calls ``extras(env)`` once per run with its guarded sinks and scoped read view; the
projection built here is the connector's target source and observation sink. Nothing under
``connector_runner/`` is edited for this kind.
"""

from __future__ import annotations

from collections.abc import Mapping

from neurosphere_connector import BindingEnvironment, ConnectorBinding
from neurosphere_core.catalog.identity import EXTRA_IDENTITY_SINK, EXTRA_IDENTITY_TARGETS

from neurosphere_workers.projections.identity.projection import IdentityProjection

__all__ = ["BINDING", "bind_entra_identity"]


def bind_entra_identity(env: BindingEnvironment) -> Mapping[str, object]:
    """The extras of one run: one projection serving as both ports."""
    projection = IdentityProjection(env)
    return {EXTRA_IDENTITY_TARGETS: projection, EXTRA_IDENTITY_SINK: projection}


BINDING = ConnectorBinding(kind="entra_identity", extras=bind_entra_identity)
