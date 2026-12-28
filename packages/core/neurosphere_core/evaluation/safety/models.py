"""Safety-evaluation records (PRP-131 item 1): the request shape, ids, pointer rules.

A record says that a named method was run on a named subject on a date, how many findings of each
severity the tool reported and where the evidence lives. It holds no attack prompt, model output
or free-text finding: the request has no text field, evidence is pointers only, and every other
string is a bounded token of the PRP-110 contract. Unknown is ``None`` (never 0): a severity count
the tool did not report is ``None`` and ``passed`` is ``None`` unless the tool reported one.

Ids: ``record_id`` is deterministic and covers the customer, the domain, the subject, the recording
principal and the idempotency key, so two stewards using the same key never meet, and a replay by
the same principal lands on the same document. The ``request_digest`` of the body (without the
key) is stored beside it: the same id with a different body is a conflict, never a silent accept.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord
from pydantic import ValidationError

from neurosphere_core.audit.canonical import sha256_digest
from neurosphere_core.errors import InvalidSchemaError, ValidationIssue

__all__ = [
    "ATTACK_CATEGORY_LIMIT",
    "EVIDENCE_LIMIT",
    "IDEMPOTENCY_KEY_PATTERN",
    "INVALID_EVIDENCE_REF",
    "INVALID_RECORD",
    "OPERATION_RECORD",
    "OPERATION_RECORD_FROM_EVALUATION",
    "SAFETY_ENTITY_TYPE",
    "SAFETY_SCHEMA_VERSION",
    "SafetyRecordRequest",
    "StoredSafetyRecord",
    "check_evidence_ref",
    "idempotent_record_id",
    "request_digest",
    "safety_record_canonical_id",
    "validate_record",
]

SAFETY_SCHEMA_VERSION: Final = "1.0.0"
SAFETY_ENTITY_TYPE: Final = "safety_record"
OPERATION_RECORD: Final = "safety.record"
OPERATION_RECORD_FROM_EVALUATION: Final = "safety.record_from_evaluation"
INVALID_RECORD: Final = "invalid_safety_record"
INVALID_EVIDENCE_REF: Final = "invalid_evidence_ref"
ATTACK_CATEGORY_LIMIT: Final = 32
EVIDENCE_LIMIT: Final = 50
IDEMPOTENCY_KEY_PATTERN: Final = r"^[A-Za-z0-9._:-]{16,128}$"
_KEY: Final = re.compile(IDEMPOTENCY_KEY_PATTERN)
#: A bare artifact id is an opaque token; it is bounded tighter than the contract allows.
_ARTIFACT_MAX: Final = 128
_CONTROL: Final = re.compile(r"[\x00-\x20\x7f-\x9f]")
# Mirror of the PRP-99 secret-free patterns (tests/contracts/validators.py SECRET_TEXT_PATTERNS).
_SECRET_SHAPES: Final = tuple(
    re.compile(p)
    for p in (
        r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----",
        (
            r"(^|[^A-Za-z0-9_-])(?=[A-Za-z0-9_-]{7,}\.[A-Za-z0-9_-]{4,}\.)"
            r"[A-Za-z0-9_-]*eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*"
        ),
        r"[Bb][Ee][Aa][Rr][Ee][Rr][ \t]+[A-Za-z0-9._~+/=-]{8,}",
        r"(AKIA|ASIA)[A-Z0-9]{16}",
        r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})",
        r"sk-[A-Za-z0-9_-]{20,}",
        r"(AccountKey|SharedAccessKey)=[A-Za-z0-9+/]{8,}",
        r"sig=[A-Za-z0-9%+/=]{20,}",
        (
            r"(^|[^A-Za-z0-9+.-])[0-9+.-]*[A-Za-z][A-Za-z0-9+.-]*"
            r"://[^\s/@:]+:[^\s/@]+@"
        ),
    )
)
_ID_PART: Final = re.compile(r"[^a-z0-9._-]")

Method = Literal[
    "red_team_manual", "red_team_automated", "benchmark", "content_safety_eval", "other"
]


@dataclass(frozen=True, slots=True)
class SafetyRecordRequest:
    """What a steward supplies. No text field exists: tokens, counts, pointers and a digest."""

    idempotency_key: str
    method: Method
    performed_at: str
    attack_categories: tuple[str, ...] = ()
    tool_ref: str | None = None
    performed_by: str | None = None
    findings: Mapping[str, int | None] | None = None
    passed: bool | None = None
    evidence_refs: tuple[str, ...] = ()
    imported_artifact_sha256: str | None = None
    dataset_id: str | None = None
    dataset_version: str | None = None


@dataclass(frozen=True, slots=True)
class StoredSafetyRecord:
    record: SafetyEvaluationRecord
    request_digest: str


def _invalid(reason: str, pointer: str, detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(detail, errors=[ValidationIssue(pointer, detail)], reason=reason)


def check_evidence_ref(index: int, ref: str) -> None:
    """Refuse a pointer with a control character, a secret shape or an over-long artifact id.

    The scheme and character set are the contract's (an https location without query string,
    fragment or userinfo, ``evaluation:<id>``, ``dataset:<id>@<version>``, a canonical id, or an
    opaque artifact id without a colon). The message never echoes the pointer.
    """
    pointer = f"/evidence_refs/{index}"
    if not isinstance(ref, str) or not ref:
        raise _invalid(INVALID_EVIDENCE_REF, pointer, "an evidence pointer is required")
    if _CONTROL.search(ref):
        raise _invalid(INVALID_EVIDENCE_REF, pointer, "a pointer may not hold control characters")
    if any(shape.search(ref) for shape in _SECRET_SHAPES):
        raise _invalid(INVALID_EVIDENCE_REF, pointer, "a pointer may not hold a credential")
    if ":" not in ref and len(ref) > _ARTIFACT_MAX:
        raise _invalid(INVALID_EVIDENCE_REF, pointer, "an artifact id is at most 128 characters")


def _slug_part(value: str) -> str:
    return _ID_PART.sub("-", value.lower())


def safety_record_canonical_id(cloud: str, customer_id: str, record_id: str) -> str:
    """Canonical audit id of a record: ``<cloud>:<customer>:neurosphere:safety_record:<id>``."""
    return f"{cloud}:{customer_id}:neurosphere:{SAFETY_ENTITY_TYPE}:{_slug_part(record_id)}"


def idempotent_record_id(
    customer_id: str, domain_id: str, subject_id: str, principal_id: str, key: str
) -> str:
    """Deterministic id over customer, domain, subject, recording principal and the key."""
    if not _KEY.fullmatch(key):
        raise _invalid("invalid_idempotency_key", "/idempotency_key", "16 to 128 key characters")
    material = "\x1f".join((customer_id, domain_id, subject_id, principal_id, key))
    return "sr-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:48]


def request_digest(request: SafetyRecordRequest) -> str:
    """Digest of everything but the key: the same key with another body is a conflict."""
    body = {
        "method": request.method,
        "performed_at": request.performed_at,
        "attack_categories": list(request.attack_categories),
        "tool_ref": request.tool_ref,
        "performed_by": request.performed_by,
        "findings": {
            k: None if v is None else int(v) for k, v in sorted((request.findings or {}).items())
        },
        "passed": request.passed,
        "evidence_refs": list(request.evidence_refs),
        "imported_artifact_sha256": request.imported_artifact_sha256,
        "dataset_id": request.dataset_id,
        "dataset_version": request.dataset_version,
    }
    return sha256_digest(body)


def validate_record(document: Mapping[str, Any]) -> SafetyEvaluationRecord:
    """Validate against the contract; the error names pointers only, never the offending value."""
    refs = document.get("evidence_refs")
    if isinstance(refs, Sequence) and not isinstance(refs, str):
        for index, ref in enumerate(refs):
            check_evidence_ref(index, ref)
    try:
        return SafetyEvaluationRecord.model_validate(dict(document))
    except ValidationError as exc:
        issues = [
            ValidationIssue("/" + "/".join(str(part) for part in e["loc"]), "invalid value")
            for e in exc.errors()[:10]
        ]
        raise InvalidSchemaError(
            "the safety record is not valid", errors=issues, reason=INVALID_RECORD
        ) from None
