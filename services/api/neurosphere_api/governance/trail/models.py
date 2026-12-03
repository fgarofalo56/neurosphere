"""Response model of the governance trail (PRP-109 item 2): API-local, no contract schema.

``GovernanceTrail`` is the ten-step chain of one policy violation, assembled from the stores that
already hold each fact. A step is ``present`` (its source object exists and is in the expected
state), ``failed`` (the object exists but ended badly: a failed delivery, an executor read-back
that did not match, a rejected approval) or ``missing`` (no evidence; never synthesized).

Everything here is metadata: ids, canonical ids, timestamps and actor pseudonyms. There is no
field that could carry interaction content, a query, a recipient address or a reason text.

No ``from __future__ import annotations``: FastAPI inspects these models.
"""

from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "STEP_NAMES",
    "GovernanceTrail",
    "StepName",
    "StepStatus",
    "TrailStep",
]

StepName = Literal[
    "registered",
    "approved",
    "captured",
    "classified",
    "violation_opened",
    "notified",
    "fix_proposed",
    "fix_approved",
    "fix_verified",
    "violation_resolved",
]
StepStatus = Literal["present", "missing", "failed"]

#: The ten steps, in the order of the scenario (the response always lists exactly these).
STEP_NAMES: Final[tuple[StepName, ...]] = (
    "registered",
    "approved",
    "captured",
    "classified",
    "violation_opened",
    "notified",
    "fix_proposed",
    "fix_approved",
    "fix_verified",
    "violation_resolved",
)


class TrailStep(BaseModel):
    """One step: its status, when it happened, the audit records that prove it and its sources."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    step: StepName
    status: StepStatus
    at: Annotated[str | None, Field(max_length=40)] = None
    """RFC 3339 instant of the source object; ``None`` for a missing step."""
    audit_ids: Annotated[list[str], Field(max_length=200)] = []
    """Audit record ids (lowercase UUIDs) that were gathered for this step."""
    actor: Annotated[str | None, Field(max_length=128)] = None
    """Actor pseudonym (never a principal id, name or address); ``None`` when none applies."""
    refs: Annotated[list[str], Field(max_length=64)] = []
    """Ids or canonical ids of the source objects (violation, interactions, intents, ...)."""


class GovernanceTrail(BaseModel):
    """The chain of one violation. ``complete`` is true only when all ten steps are present."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    violation_id: str
    domain_id: str
    steps: Annotated[list[TrailStep], Field(min_length=10, max_length=10)]
    complete: bool
    chain_verified: bool
    """``verify_chain`` passed over every gathered audit record (False when none were gathered)."""
    truncated: bool
    """A bound was hit (200 audit records, 20 interactions, the intent scan): the trail may omit
    evidence that exists."""
