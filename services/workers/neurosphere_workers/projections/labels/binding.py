"""Runner bindings for the label connectors (PRP-117 hook, PRP-120 clarification 8).

Declared in ``services/workers/pyproject.toml`` under ``neurosphere.connector_bindings``:
``purview`` -> ``BINDING`` and ``unity_catalog`` -> ``UNITY_BINDING`` (the same projection for
PRP-121's connector, which applies the Unity normalisation rule from
``neurosphere_core.catalog.labels.normalise`` once it registers one; the default rule applies until
then). The runner calls ``extras(env)`` once per run; nothing under ``connector_runner/`` is edited.
"""

from __future__ import annotations

from collections.abc import Mapping

from neurosphere_connector import BindingEnvironment, ConnectorBinding
from neurosphere_core.catalog.labels import EXTRA_LABEL_SINK, EXTRA_LABEL_TARGETS

from neurosphere_workers.projections.labels.projection import LabelProjection

__all__ = ["BINDING", "UNITY_BINDING", "bind_purview", "bind_unity_catalog"]


def _extras(env: BindingEnvironment, system: str) -> Mapping[str, object]:
    projection = LabelProjection(env, system)
    return {EXTRA_LABEL_TARGETS: projection, EXTRA_LABEL_SINK: projection}


def bind_purview(env: BindingEnvironment) -> Mapping[str, object]:
    return _extras(env, "purview")


def bind_unity_catalog(env: BindingEnvironment) -> Mapping[str, object]:
    return _extras(env, "unity_catalog")


BINDING = ConnectorBinding(kind="purview", extras=bind_purview)
UNITY_BINDING = ConnectorBinding(kind="unity_catalog", extras=bind_unity_catalog)
