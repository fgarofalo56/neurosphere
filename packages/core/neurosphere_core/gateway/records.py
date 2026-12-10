"""Durable, append-only apply-record store for the APIM write connector (PRP-34 item 2).

The connector's ``ApplyRecordStore`` protocol (``append`` / ``latest``) is satisfied here
structurally: core never imports a connector, so the store is generic over the record model and
reads only five JSON facets of it (``id``, ``gateway_id``, ``target``, ``plan_digest``,
``status``). Wire it with the connector's model, e.g.
``CosmosGatewayRecordStore.from_client(..., model=ApplyRecord)``.

Rules every implementation enforces (not by convention):

* Append-only. Every ``append`` adds a new version; nothing is replaced or deleted. ``latest``
  returns the newest version, ``history`` all of them in order.
* A record's plan is immutable once it is reviewed: a later version must carry the SAME
  ``gateway_id``, ``target`` and ``plan_digest`` as the first, else ``stale_version`` reason
  ``apply_record_immutable``. Nothing is appended after a terminal status (``rolled_back``,
  ``rollback_failed``).
* ``running(gateway_id)`` is True while any record of the gateway has ``applying`` as its newest
  status; the mode switch refuses to flip a busy gateway (``gateway_applying``).

The Cosmos implementation lives in the ``gateways`` container (same partition as the gateway's
registration): ``doc_type = gateway_apply_record`` version documents
(``id = rec-<record id>-v<version>``) and one ``doc_type = gateway_apply_head`` pointer per record
(``id = rechead-<record id>``) that holds the newest version and status, so ``running`` is a
bounded query. A crash between the version write and the head move is repaired by the next
append (the orphan version becomes the head before anything new is written).
"""

from __future__ import annotations

import copy
import importlib
import itertools
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from pydantic import BaseModel

from neurosphere_core.errors import (
    InvalidSchemaError,
    StaleVersionError,
)

__all__ = [
    "APPLY_RECORD_CONFLICT",
    "APPLY_RECORD_IMMUTABLE",
    "HEAD_DOC_TYPE",
    "RECORD_DOC_TYPE",
    "RUNNING_STATUS",
    "TERMINAL_STATUSES",
    "CosmosGatewayRecordStore",
    "InMemoryGatewayRecordStore",
]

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


class InMemoryGatewayRecordStore[R: BaseModel]:
    """Per-process store with the same rules (tests, local sandbox). ``fail_with`` = outage."""

    def __init__(self, model: type[R]) -> None:
        self._model = model
        self._versions: dict[str, list[dict[str, Any]]] = {}
        self._order = itertools.count()
        self.error: Exception | None = None

    def fail_with(self, error: Exception | None) -> None:
        self.error = error

    def _check(self) -> None:
        if self.error is not None:
            raise self.error

    async def append(self, record: R) -> None:
        self._check()
        document = record.model_dump(mode="json")
        new = _facets(document)
        versions = self._versions.get(new.id)
        _check_append(_facets(versions[-1]) if versions else None, new)
        self._versions.setdefault(new.id, []).append(copy.deepcopy(document))

    async def latest(self, record_id: str) -> R | None:
        self._check()
        versions = self._versions.get(record_id)
        return self._model.model_validate(versions[-1]) if versions else None

    async def history(self, record_id: str) -> tuple[R, ...]:
        self._check()
        return tuple(self._model.model_validate(v) for v in self._versions.get(record_id, ()))

    async def running(self, gateway_id: str) -> bool:
        self._check()
        return any(
            v[-1].get("gateway_id") == gateway_id and v[-1].get("status") == RUNNING_STATUS
            for v in self._versions.values()
            if v
        )


if TYPE_CHECKING:
    from neurosphere_core.gateway.records_cosmos import CosmosGatewayRecordStore

_MOVED: Final = frozenset({"CosmosGatewayRecordStore"})


def __getattr__(name: str) -> Any:
    """PEP 562 shim: the moved implementation loads on first access (PRP-87 item 6)."""
    if name in _MOVED:
        return getattr(importlib.import_module(__name__ + "_cosmos"), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
