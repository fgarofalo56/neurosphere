"""Request and response models of the catalog identity routes (PRP-118 item 5).

The run-as body names a subject and an identity (kind plus client id and/or resource id). Scope is
never taken from the body: a ``cloud``, ``customer_id`` or ``domain_id`` key is ignored, and the
subject id's cloud and customer are compared with the server identity.
"""

from __future__ import annotations

from typing import Annotated, Literal

from neurosphere_contracts.catalog.v1.runs_as import RunsAsRelation
from neurosphere_contracts.catalog.v1.workload_identity import WorkloadIdentity
from neurosphere_core.catalog.identity import SubjectIdentityView
from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "DECLARABLE_KINDS",
    "RunAsRequest",
    "RunAsResponse",
    "SubjectIdentityResponse",
]

#: Identity kinds an operator may declare: every contract kind. ``entra_agent_id`` is a documented
#: service principal subtype (verification file, U-9); its entitlements use the same endpoints.
DECLARABLE_KINDS = (
    "app_registration",
    "service_principal",
    "managed_identity_system",
    "managed_identity_user",
    "entra_agent_id",
    "other",
)


class RunAsRequest(BaseModel):
    """Declare that ``subject_id`` runs as one workload identity.

    Unknown keys (including any cloud, customer or domain) are ignored, never used.
    """

    model_config = ConfigDict(extra="ignore")

    subject_id: Annotated[str, Field(min_length=1, max_length=512)]
    identity_kind: Literal[
        "app_registration",
        "service_principal",
        "managed_identity_system",
        "managed_identity_user",
        "entra_agent_id",
        "other",
    ]
    client_id: Annotated[str | None, Field(default=None, max_length=64)] = None
    resource_id: Annotated[str | None, Field(default=None, max_length=1024)] = None
    display_name: Annotated[str | None, Field(default=None, min_length=1, max_length=200)] = None


class RunAsResponse(BaseModel):
    """The identity (created or reused) and the ``runs_as`` edge."""

    model_config = ConfigDict(extra="forbid")

    identity: WorkloadIdentity
    edge: RunsAsRelation
    identity_created: bool
    edge_created: bool


class SubjectIdentityResponse(SubjectIdentityView):
    """A subject's run-as identities, their in-scope entitlements and collection state."""
