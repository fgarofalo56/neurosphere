"""Agent identity and entitlements (PRP-118): ids, observations, role map, ports and view."""

from neurosphere_core.catalog.identity.ids import (
    entitled_to_edge_id,
    entitlement_key,
    normalise_client_id,
    normalise_resource_id,
    resource_within,
    runs_as_edge_id,
    workload_identity_id,
)
from neurosphere_core.catalog.identity.observations import (
    COLLECTION_STATES,
    MAX_ENTITLEMENTS_PER_IDENTITY,
    CollectionState,
    EntitlementObservation,
    IdentityObservation,
)
from neurosphere_core.catalog.identity.ports import (
    EXTRA_IDENTITY_SINK,
    EXTRA_IDENTITY_TARGETS,
    MAX_TARGETS_PER_RUN,
    IdentityObservationSink,
    IdentityTarget,
    IdentityTargetSource,
)
from neurosphere_core.catalog.identity.role_map import (
    UNMAPPED_ROLE,
    RoleAccess,
    RoleAccessMap,
    to_entitlement,
)
from neurosphere_core.catalog.identity.view import (
    RUN_AS_SUBJECT_TYPES,
    EntitlementView,
    IdentityView,
    SubjectIdentityView,
    identity_view,
)

__all__ = [
    "COLLECTION_STATES",
    "EXTRA_IDENTITY_SINK",
    "EXTRA_IDENTITY_TARGETS",
    "MAX_ENTITLEMENTS_PER_IDENTITY",
    "MAX_TARGETS_PER_RUN",
    "RUN_AS_SUBJECT_TYPES",
    "UNMAPPED_ROLE",
    "CollectionState",
    "EntitlementObservation",
    "EntitlementView",
    "IdentityObservation",
    "IdentityObservationSink",
    "IdentityTarget",
    "IdentityTargetSource",
    "IdentityView",
    "RoleAccess",
    "RoleAccessMap",
    "SubjectIdentityView",
    "entitled_to_edge_id",
    "entitlement_key",
    "identity_view",
    "normalise_client_id",
    "normalise_resource_id",
    "resource_within",
    "runs_as_edge_id",
    "to_entitlement",
    "workload_identity_id",
]
