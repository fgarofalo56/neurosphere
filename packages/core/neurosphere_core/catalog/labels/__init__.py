"""Customer labels and sensitivity precedence (PRP-120): cloud-neutral model.

A Purview connector (PRP-120), Unity Catalog (PRP-121) and a Fabric OneLake catalog connector
(issue 585) all feed this model through ``LabelRun`` observations and the same ``LabelMapping``.
"""

from neurosphere_core.catalog.labels.coverage import (
    LABEL_SYSTEMS,
    PURVIEW_END_OF_SUPPORT,
    LabelCoverage,
    LabelState,
    SystemCoverage,
    build_coverage,
    system_state,
)
from neurosphere_core.catalog.labels.mapping_store import (
    LABEL_MAPPING_KIND,
    LabelMappingStore,
    LabelResolver,
    PreparedLabels,
)
from neurosphere_core.catalog.labels.normalise import normalise_asset_ref
from neurosphere_core.catalog.labels.observations import (
    MAX_ASSETS_PER_RUN,
    MAX_LINEAGE_PER_RUN,
    AssetObservation,
    LabelKind,
    LabelRun,
    LabelSystem,
    LabelValue,
    LineageObservation,
)
from neurosphere_core.catalog.labels.ports import (
    EXTRA_LABEL_SINK,
    EXTRA_LABEL_TARGETS,
    MAX_TARGETS_PER_RUN,
    InferredSensitivity,
    InferredSensitivityReader,
    LabelConnectionSource,
    LabelMappingSource,
    LabelObservationSink,
    LabelTargetSource,
    NoInference,
    SystemConnection,
)
from neurosphere_core.catalog.labels.precedence import (
    CLASSIFICATION_ORDER,
    EffectiveSensitivity,
    SensitivitySource,
    effective_sensitivity,
    label_key,
)

__all__ = [
    "CLASSIFICATION_ORDER",
    "EXTRA_LABEL_SINK",
    "EXTRA_LABEL_TARGETS",
    "LABEL_MAPPING_KIND",
    "LABEL_SYSTEMS",
    "MAX_ASSETS_PER_RUN",
    "MAX_LINEAGE_PER_RUN",
    "MAX_TARGETS_PER_RUN",
    "PURVIEW_END_OF_SUPPORT",
    "AssetObservation",
    "EffectiveSensitivity",
    "InferredSensitivity",
    "InferredSensitivityReader",
    "LabelConnectionSource",
    "LabelCoverage",
    "LabelKind",
    "LabelMappingSource",
    "LabelMappingStore",
    "LabelObservationSink",
    "LabelResolver",
    "LabelRun",
    "LabelState",
    "LabelSystem",
    "LabelTargetSource",
    "LabelValue",
    "LineageObservation",
    "NoInference",
    "PreparedLabels",
    "SensitivitySource",
    "SystemConnection",
    "SystemCoverage",
    "build_coverage",
    "effective_sensitivity",
    "label_key",
    "normalise_asset_ref",
    "system_state",
]
