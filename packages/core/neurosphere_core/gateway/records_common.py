"""Leaf definitions shared by ``records`` and ``records_cosmos`` (imports neither)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from neurosphere_core.errors import (
    InvalidSchemaError,
    StaleVersionError,
)

RECORD_DOC_TYPE: Final = "gateway_apply_record"
HEAD_DOC_TYPE: Final = "gateway_apply_head"
RUNNING_STATUS: Final = "applying"
TERMINAL_STATUSES: Final = frozenset({"rolled_back", "rollback_failed"})
APPLY_RECORD_IMMUTABLE: Final = "apply_record_immutable"
APPLY_RECORD_CONFLICT: Final = "apply_record_conflict"
_MAX_REPAIRS: Final = 3


@dataclass(frozen=True)
class _Facets:
    id: str
    gateway_id: str
    target: str
    plan_digest: str
    status: str


def _facets(document: Mapping[str, Any]) -> _Facets:
    values: dict[str, str] = {}
    for name in ("id", "gateway_id", "target", "plan_digest", "status"):
        value = document.get(name)
        if not isinstance(value, str) or not value:
            raise InvalidSchemaError(f"apply record has no {name}", reason="bad_apply_record")
        values[name] = value
    return _Facets(**values)


def _immutable(detail: str) -> StaleVersionError:
    return StaleVersionError(detail, reason=APPLY_RECORD_IMMUTABLE)


def _check_append(head: _Facets | None, new: _Facets) -> None:
    if head is None:
        return
    if head.status in TERMINAL_STATUSES:
        raise _immutable("the apply record is closed")
    if (head.gateway_id, head.target, head.plan_digest) != (
        new.gateway_id,
        new.target,
        new.plan_digest,
    ):
        raise _immutable("the reviewed plan of an apply record cannot change")
