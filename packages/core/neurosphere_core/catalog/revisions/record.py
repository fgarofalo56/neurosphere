"""Revision record helpers: canonical digest, builder and the checks the contract leaves to core.

The stored record is the contract's ``EntityRevision`` (PRP-70). Its docstring leaves three
checks to core, all done by :func:`check_revision`: that ``revision_id`` is
``<entity_id>@<entity_version>``
(and that both equal the body's own id and version), ``previous_version < entity_version``, and
that ``body`` validates against the entity's own model (the generated union cannot pin it).

**body_sha256 serialization (defined here, PRP-70 only fixes the shape).** ``"sha256:"`` followed
by the lowercase hex SHA-256 of the UTF-8 bytes of::

    json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))

Every field is included, ``None`` values too (no ``exclude_none``), so a change from absent to
``null`` cannot hide; ``ensure_ascii`` stays at its default (non-ASCII is ``\\uXXXX``-escaped).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final, Literal

from neurosphere_contracts.catalog.v1.entity_revision import EntityRevision
from pydantic import BaseModel, RootModel, ValidationError

from neurosphere_core.catalog.repo.documents import ENTITY_MODELS
from neurosphere_core.catalog.rules import format_timestamp
from neurosphere_core.errors import InvalidSchemaError, ValidationIssue

__all__ = [
    "SERVER_OWNED_FIELDS",
    "body_digest",
    "build_revision",
    "changed_field_names",
    "check_revision",
    "plain",
    "revision_id_for",
]

#: Top-level entity fields the server rewrites on every write; they are never "changes".
SERVER_OWNED_FIELDS: Final = frozenset({"etag", "updated_at", "version"})
_REVISION_SCHEMA_VERSION: Final = "1.0.0"
_MAX_CHANGED_FIELDS: Final = 64

Operation = Literal["create", "update", "deprecate", "recertify", "retire", "import", "projection"]


def plain(value: Any) -> Any:
    """Unwrap generated ``RootModel`` values (some are nested twice) to the plain value."""
    while isinstance(value, RootModel):
        value = value.root
    return value


def revision_id_for(entity_id: str, entity_version: int) -> str:
    return f"{entity_id}@{entity_version}"


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def body_digest(body: BaseModel) -> str:
    """``sha256:<hex>`` over the canonical serialization described in the module docstring."""
    return "sha256:" + hashlib.sha256(_canonical_json(body.model_dump(mode="json"))).hexdigest()


def changed_field_names(
    current: Mapping[str, Any], previous: Mapping[str, Any] | None
) -> list[str]:
    """Sorted top-level names that differ; server-owned fields excluded.

    With no ``previous`` (the history starts here) every populated field counts as changed.
    """
    if previous is None:
        names = {k for k, v in current.items() if v is not None}
    else:
        names = {k for k in current.keys() | previous.keys() if current.get(k) != previous.get(k)}
    return sorted(names - SERVER_OWNED_FIELDS)


def build_revision(
    entity: BaseModel,
    *,
    operation: Operation,
    previous: BaseModel | None,
    recorded_by: str | None,
    recorded_at: datetime | str,
    audit_id: str | None = None,
    correlation_id: str | None = None,
    change_reason: str | None = None,
) -> EntityRevision:
    """Build the revision of ``entity`` (the entity as stored, ETag and version already set).

    ``previous`` is the entity at its prior version (``None`` for a create or when the history
    starts here); it supplies ``previous_version`` and ``changed_fields``. The result has been
    through :func:`check_revision`.
    """
    current = entity.model_dump(mode="json")
    before = None if previous is None else previous.model_dump(mode="json")
    stamp = recorded_at if isinstance(recorded_at, str) else format_timestamp(recorded_at)
    version = int(current["version"])
    document: dict[str, Any] = {
        "schema_version": _REVISION_SCHEMA_VERSION,
        "revision_id": revision_id_for(str(current["id"]), version),
        "entity_id": current["id"],
        "entity_type": current["entity_type"],
        "entity_version": version,
        "previous_version": None if before is None else int(before["version"]),
        "cloud": current["cloud"],
        "customer_id": current["customer_id"],
        "domain_id": current["domain_id"],
        "operation": operation,
        "recorded_at": stamp,
        "recorded_by": recorded_by,
        "changed_fields": changed_field_names(current, before)[:_MAX_CHANGED_FIELDS],
        "change_reason": change_reason,
        "audit_id": audit_id,
        "correlation_id": correlation_id,
        "body_sha256": body_digest(entity),
        "body": current,
    }
    try:
        revision = EntityRevision.model_validate(document)
    except ValidationError as exc:
        raise _invalid("revision does not satisfy the EntityRevision contract") from exc
    check_revision(revision)
    return revision


def _invalid(detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(
        detail, errors=[ValidationIssue("/revision", detail)], reason="revision_invalid"
    )


def check_revision(revision: EntityRevision) -> None:
    """Raise ``InvalidSchemaError`` (reason ``revision_invalid``) unless the record is coherent."""
    body = revision.body.model_dump(mode="json")
    expected_id = revision_id_for(plain(revision.entity_id), plain(revision.entity_version))
    if revision.revision_id != expected_id:
        raise _invalid("revision_id must equal '<entity_id>@<entity_version>'")
    pairs = (
        (plain(revision.entity_id), body.get("id")),
        (plain(revision.entity_version), body.get("version")),
        (plain(revision.entity_type), body.get("entity_type")),
        (plain(revision.cloud), body.get("cloud")),
        (plain(revision.customer_id), body.get("customer_id")),
        (plain(revision.domain_id), body.get("domain_id")),
    )
    if any(left != right for left, right in pairs):
        raise _invalid("revision header does not match its body")
    previous = revision.previous_version
    if previous is not None and plain(previous) >= plain(revision.entity_version):
        raise _invalid("previous_version must be lower than entity_version")
    model = ENTITY_MODELS.get(plain(revision.entity_type))
    if model is None:
        raise _invalid("unknown entity_type")
    try:
        model.model_validate(body)
    except ValidationError as exc:
        raise _invalid("body does not satisfy its entity model") from exc
    if revision.body_sha256 != body_digest(revision.body):
        raise _invalid("body_sha256 does not match the body")
