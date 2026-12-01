"""Response models of the catalog version-history routes (PRP-76 item 2).

The stored record is the contract's ``EntityRevision`` (PRP-70). It has no ``reconstructed`` field
and this PRP edits no contract, so the list route wraps it in a view. The view's ``revision`` is
an API-local mirror of the contract's JSON (same member names and values, built with
``model_validate(revision.model_dump(mode="json"))``, the access routes' pattern): using the
contract class itself as a ``response_model`` renames the existing ``CorrelationId`` component in
``openapi.json`` (two distinct classes share the name), which this item must not do. The diff
route answers the contract ``EntityRevisionDiff`` itself (that one renames nothing).

Class names are prefixed ``Revision`` and stay stable because FastAPI publishes them as
``openapi.json`` components.

Gap representation (documented choice): the list response carries ``gaps``, the entity versions
that no stored revision covers although the entity passed through them. A gap is a version between
two stored revisions of one page, or a version newer than the newest stored revision up to the
entity's current version (the first page only). Versions older than the oldest stored revision are
not gaps: history starts when revisions were first written, and nothing earlier is ever invented.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

__all__ = ["RevisionListResponse", "RevisionRecordView", "RevisionView"]


class RevisionRecordView(BaseModel):
    """The contract ``EntityRevision`` as JSON (see the module docstring)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: StrictStr
    revision_id: StrictStr = Field(description="'<entity id>@<entity version>'.")
    entity_id: StrictStr
    entity_type: StrictStr
    entity_version: StrictInt
    previous_version: StrictInt | None = None
    cloud: StrictStr
    customer_id: StrictStr
    domain_id: StrictStr
    operation: StrictStr = Field(
        description="create, update, deprecate, recertify, retire, import or projection."
    )
    recorded_at: StrictStr
    recorded_by: StrictStr | None = Field(
        default=None, description="Pseudonymous person id; null for workers and connectors."
    )
    changed_fields: list[StrictStr]
    change_reason: StrictStr | None = None
    audit_id: StrictStr | None = None
    correlation_id: StrictStr | None = None
    body_sha256: StrictStr
    body: dict[str, Any] = Field(description="The full entity document at that version.")


class RevisionView(BaseModel):
    """One revision as the API presents it."""

    model_config = ConfigDict(extra="forbid")

    revision: RevisionRecordView
    reconstructed: StrictBool = Field(
        default=False,
        description=(
            "True when this revision was synthesized from the current entity because no revision "
            "was ever stored for it (an entity written before revisions existed). It is never "
            "stored and no earlier version is invented."
        ),
    )


class RevisionListResponse(BaseModel):
    """A page of revisions, newest first."""

    model_config = ConfigDict(extra="forbid")

    items: list[RevisionView]
    next_cursor: str | None = None
    gaps: list[int] = Field(
        default_factory=list,
        max_length=100,
        description=(
            "Entity versions with no stored revision (for example a revision write that failed); "
            "empty when the history is contiguous. At most 100 are listed."
        ),
    )
