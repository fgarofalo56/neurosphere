"""Field-level diff between two retained revisions of one entity (computed on read, never stored).

Paths are RFC 6901 pointers over the entity document; nested object members become deeper paths
and a value is only ever a scalar or a list. A nested object that cannot be expressed that way
(deeper than six segments, or a key outside ``[a-z0-9_]{1,64}``) is reported as one leaf whose
value is its canonical JSON text. ``None`` and a missing member are the same thing. Server-owned
top-level fields (``etag``, ``updated_at``, ``version``) are ignored. Order is by path, so equal
inputs give equal output; at most 200 changes are returned, ``truncated`` says more existed.
"""

from __future__ import annotations

import json
import re
from typing import Any, Final

from neurosphere_contracts.catalog.v1.entity_revision import EntityRevision
from neurosphere_contracts.catalog.v1.entity_revision_diff import (
    EntityRevisionCapabilityChanges,
    EntityRevisionChange,
    EntityRevisionDiff,
    EntityRevisionTagChanges,
)
from pydantic import ValidationError

from neurosphere_core.catalog.revisions.record import SERVER_OWNED_FIELDS, plain
from neurosphere_core.errors import InvalidSchemaError, ValidationIssue

__all__ = ["MAX_DIFF_CHANGES", "diff_revisions"]

MAX_DIFF_CHANGES: Final = 200
_MAX_DEPTH: Final = 6
_SEGMENT: Final = re.compile(r"[a-z0-9_]{1,64}")
_SCHEMA_VERSION: Final = "1.0.0"


def _invalid(detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(
        detail, errors=[ValidationIssue("/revisions", detail)], reason="revision_range_invalid"
    )


def _leaf(value: Any) -> Any:
    if isinstance(value, bool) or value is None or isinstance(value, str | list):
        return value
    if isinstance(value, int | float):
        return float(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"))  # pragma: no cover


def _flatten(value: Any, prefix: str, depth: int, out: dict[str, Any]) -> None:
    if isinstance(value, dict) and value:
        keys = [str(k) for k in value]
        if depth < _MAX_DEPTH and all(_SEGMENT.fullmatch(k) for k in keys):
            for key in sorted(keys):
                _flatten(value[key], f"{prefix}/{key}", depth + 1, out)
            return
        out[prefix] = json.dumps(value, sort_keys=True, separators=(",", ":"))
        return
    if isinstance(value, dict):  # an empty object carries no members
        return
    if value is not None:
        out[prefix] = _leaf(value)


def _flat(body: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in sorted(body):
        if key not in SERVER_OWNED_FIELDS:
            _flatten(body[key], f"/{key}", 1, out)
    return out


def _members(body: dict[str, Any], name: str) -> set[str]:
    value = body.get(name)
    return {str(v) for v in value} if isinstance(value, list) else set()


def diff_revisions(older: EntityRevision, newer: EntityRevision) -> EntityRevisionDiff:
    """Differences from ``older`` to ``newer``; raises ``InvalidSchemaError`` for a bad pair."""
    if plain(older.entity_id) != plain(newer.entity_id):
        raise _invalid("revisions belong to different entities")
    if plain(older.entity_version) >= plain(newer.entity_version):
        raise _invalid("from_version must be lower than to_version")
    before_body = older.body.model_dump(mode="json")
    after_body = newer.body.model_dump(mode="json")
    before, after = _flat(before_body), _flat(after_body)
    changes: list[EntityRevisionChange] = []
    for path in sorted(before.keys() | after.keys()):
        old, new = before.get(path), after.get(path)
        if old == new:
            continue
        op = "added" if old is None else "removed" if new is None else "changed"
        changes.append(EntityRevisionChange(path=path, op=op, before=old, after=new))
    old_caps, new_caps = _members(before_body, "capabilities"), _members(after_body, "capabilities")
    old_tags, new_tags = _members(before_body, "tags"), _members(after_body, "tags")
    try:
        return EntityRevisionDiff(
            schema_version=_SCHEMA_VERSION,  # pyright: ignore[reportArgumentType]
            entity_id=newer.entity_id,
            entity_type=newer.entity_type,
            from_version=older.entity_version,
            to_version=newer.entity_version,
            changes=changes[:MAX_DIFF_CHANGES],
            capability_changes=EntityRevisionCapabilityChanges(
                added=sorted(new_caps - old_caps),  # pyright: ignore[reportArgumentType]
                removed=sorted(old_caps - new_caps),  # pyright: ignore[reportArgumentType]
            ),
            tag_changes=EntityRevisionTagChanges(
                added=sorted(new_tags - old_tags),  # pyright: ignore[reportArgumentType]
                removed=sorted(old_tags - new_tags),  # pyright: ignore[reportArgumentType]
            ),
            truncated=len(changes) > MAX_DIFF_CHANGES,
        )
    except ValidationError as exc:  # pragma: no cover - inputs were validated revisions
        raise _invalid("diff does not satisfy the EntityRevisionDiff contract") from exc
