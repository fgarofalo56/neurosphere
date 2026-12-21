"""Wire models of the safety-record routes (PRP-131 item 2).

The request has NO free-text field. Every string is a bounded token, a timestamp, a hash, an
evidence pointer (checked again by the service: scheme, length, control characters, credential
shapes) or the idempotency key. A severity count that is left out is ``null`` (unknown), never 0;
``passed`` is ``null`` unless the caller reports a pass flag the tool gave. ``extra='forbid'``
turns any other property (for example ``prompt`` or ``notes``) into a 422 that names no value.

No ``from __future__ import annotations``: FastAPI inspects these models.
"""

from typing import Annotated, Literal

from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord
from neurosphere_core.evaluation.safety import IDEMPOTENCY_KEY_PATTERN, SafetyRecordRequest
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

__all__ = ["DatasetBody", "FindingsBody", "RecordBody", "RecordList", "request_of"]

_TIMESTAMP = (
    r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:"
    r"[0-5][0-9](\.[0-9]{1,9})?Z$"
)
_LOWER_NAME = r"^[a-z0-9][a-z0-9._-]{0,127}$"
_PERSON = r"^(commercial|government):[a-z0-9._-]{1,128}:entra:person:p-[0-9a-f]{64}$"
Category = Annotated[StrictStr, Field(pattern=_LOWER_NAME)]
Pointer = Annotated[StrictStr, Field(min_length=1, max_length=512)]
Count = Annotated[StrictInt | None, Field(ge=0, le=1_000_000)]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FindingsBody(_Body):
    """Findings per severity as the tool reported them; omitted or null means not reported."""

    critical: Count = None
    high: Count = None
    medium: Count = None
    low: Count = None
    info: Count = None


class DatasetBody(_Body):
    dataset_id: Annotated[StrictStr, Field(pattern=r"^[a-z0-9][a-z0-9._:/=-]{0,255}$")]
    dataset_version: Annotated[StrictStr, Field(pattern=r"^[A-Za-z0-9._+-]{1,64}$")]


class RecordBody(_Body):
    idempotency_key: Annotated[StrictStr, Field(pattern=IDEMPOTENCY_KEY_PATTERN)]
    method: Literal[
        "red_team_manual", "red_team_automated", "benchmark", "content_safety_eval", "other"
    ]
    performed_at: Annotated[StrictStr, Field(pattern=_TIMESTAMP)]
    attack_categories: Annotated[
        list[Annotated[StrictStr, Field(pattern=_LOWER_NAME)]], Field(max_length=32)
    ] = []
    tool_ref: Annotated[StrictStr | None, Field(pattern=_LOWER_NAME)] = None
    performed_by: Annotated[StrictStr | None, Field(pattern=_PERSON, max_length=512)] = None
    findings: FindingsBody | None = None
    passed: StrictBool | None = None
    evidence_refs: Annotated[
        list[Annotated[StrictStr, Field(min_length=1, max_length=512)]], Field(max_length=50)
    ] = []
    imported_artifact_sha256: Annotated[StrictStr | None, Field(pattern=r"^[a-f0-9]{64}$")] = None
    dataset: DatasetBody | None = None


class RecordList(_Body):
    available: bool
    unavailable_reason: str | None = None
    items: list[SafetyEvaluationRecord]
    truncated: bool


def request_of(body: RecordBody) -> SafetyRecordRequest:
    return SafetyRecordRequest(
        idempotency_key=body.idempotency_key,
        method=body.method,
        performed_at=body.performed_at,
        attack_categories=tuple(body.attack_categories),
        tool_ref=body.tool_ref,
        performed_by=body.performed_by,
        findings=None if body.findings is None else body.findings.model_dump(),
        passed=body.passed,
        evidence_refs=tuple(body.evidence_refs),
        imported_artifact_sha256=body.imported_artifact_sha256,
        dataset_id=None if body.dataset is None else body.dataset.dataset_id,
        dataset_version=None if body.dataset is None else body.dataset.dataset_version,
    )
