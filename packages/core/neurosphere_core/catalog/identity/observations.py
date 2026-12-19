"""What the identity connector observed for one workload identity (PRP-118).

The connector turns vendor responses into these records and nothing else: no display name, no
user principal name, no response body and no token can be carried, because the fields are
bounded and typed. The projection maps them to catalog edges.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator

__all__ = [
    "COLLECTION_STATES",
    "MAX_ENTITLEMENTS_PER_IDENTITY",
    "CollectionState",
    "EntitlementObservation",
    "IdentityObservation",
    "IdentitySurface",
    "ObservedGrantKind",
    "TargetKind",
]

CollectionState = Literal["collected", "partial", "not_collected", "failed"]
COLLECTION_STATES: Final = ("collected", "partial", "not_collected", "failed")
ObservedGrantKind = Literal[
    "azure_role_assignment", "app_role_assignment", "delegated_permission_grant", "directory_role"
]
#: ``arm_scope``: an Azure scope path; ``entra_object``: a directory object id (the resource
#: service principal of an app role or grant); ``tenant``: tenant-wide (directory roles).
TargetKind = Literal["arm_scope", "entra_object", "tenant"]
#: Collection surfaces, named in ``attributes.entitlement_planes``.
IdentitySurface = Literal["directory", "azure_rbac"]

#: Per identity and per run. More is ``truncated`` (``partial``), never silently dropped.
MAX_ENTITLEMENTS_PER_IDENTITY: Final = 400

_ROLE = r"^[A-Za-z0-9][A-Za-z0-9 ._:/()-]{0,255}$"
_REF = r"^[^?\x00-\x1f\x7f]{1,1024}$"
_REASON = r"^[a-z][a-z0-9_]{0,63}$"


class EntitlementObservation(BaseModel):
    """One role assignment or permission grant seen for an identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    grant_kind: ObservedGrantKind
    role_or_permission: Annotated[StrictStr, Field(pattern=_ROLE)]
    role_definition_ref: Annotated[StrictStr, Field(pattern=_REF)] | None = None
    scope_ref: Annotated[StrictStr, Field(pattern=_REF)] | None = None
    target_kind: TargetKind
    target_ref: Annotated[StrictStr, Field(pattern=_REF)] | None = None
    source: Literal["entra_graph", "arm"]

    @field_validator("role_definition_ref", "scope_ref")
    @classmethod
    def _no_userinfo(cls, value: str | None) -> str | None:
        # Same rule as the contract's ExternalAssetRef "not" clause (the generator drops it).
        if value is not None and "@" in value.split("/")[0]:
            raise ValueError("a reference may not carry userinfo")
        return value


class IdentityObservation(BaseModel):
    """The outcome of one run for one identity.

    ``complete_kinds`` lists the grant kinds whose surface was read completely for this identity:
    only those take part in ending entitlements that were not seen again. A truncated or failed
    surface is absent from it, so it changes nothing.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    identity_id: Annotated[StrictStr, Field(max_length=512)]
    collection: CollectionState
    reason: Annotated[StrictStr, Field(pattern=_REASON)] | None = None
    surfaces: tuple[IdentitySurface, ...] = ()
    complete_kinds: frozenset[ObservedGrantKind] = frozenset()
    entitlements: Annotated[
        tuple[EntitlementObservation, ...], Field(max_length=MAX_ENTITLEMENTS_PER_IDENTITY)
    ] = ()
    truncated: bool = False
    observed_at: datetime
