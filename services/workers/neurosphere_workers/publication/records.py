"""Read access to the APIM connector's durable apply records (PRP-34 item 10).

The executor worker writes apply records through ``CosmosGatewayRecordStore`` with the
connector's ``ApplyRecord`` model, one store per gateway partition ``(customer_id, domain_id)``
of the ``gateways`` container (``neurosphere_workers.actions.apim.apim_record_store``). Recording
a Grant publication needs to READ the record of the publish (which resources it ``created``), in
the API (``app.state.apim_apply_records``) and in the worker's post-success recorder.

:class:`ApplyRecordLookup` is that read side: ``for_domain`` returns the store of one partition,
over the SAME container and the same core store class, read with :class:`RecordedApply`, a
read-only view of the facets the catalog records (ids, status, and per step the name, operation
and ownership). It never imports the connector, so the API stays free of connector packages.

The Cosmos lookup lives in ``records_cosmos`` (PRP-88 item 5); the old name still resolves here
through a lazy shim, so this module imports no Azure SDK itself.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any, Final, Protocol, runtime_checkable

from neurosphere_core.gateway.records import InMemoryGatewayRecordStore

from neurosphere_workers.publication.records_common import RecordedApply, RecordedStep

__all__ = [
    "ApplyRecordLookup",
    "ApplyRecordReader",
    "CosmosApplyRecordLookup",
    "InMemoryApplyRecordLookup",
    "RecordedApply",
    "RecordedStep",
    "reader_for",
]

if TYPE_CHECKING:
    from neurosphere_workers.publication.records_cosmos import CosmosApplyRecordLookup

_MOVED: Final = frozenset({"CosmosApplyRecordLookup"})


@runtime_checkable
class ApplyRecordReader(Protocol):
    async def latest(self, record_id: str) -> Any: ...


@runtime_checkable
class ApplyRecordLookup(Protocol):
    def for_domain(self, customer_id: str, domain_id: str) -> ApplyRecordReader:
        """The apply-record store of one gateway partition."""
        ...


class InMemoryApplyRecordLookup:
    """Per-process partitions (``NS_ENV=local`` with an in-memory gateway store, tests)."""

    def __init__(self) -> None:
        self._stores: dict[tuple[str, str], InMemoryGatewayRecordStore[RecordedApply]] = {}

    def for_domain(
        self, customer_id: str, domain_id: str
    ) -> InMemoryGatewayRecordStore[RecordedApply]:
        key = (customer_id, domain_id)
        if key not in self._stores:
            self._stores[key] = InMemoryGatewayRecordStore(RecordedApply)
        return self._stores[key]


def reader_for(records: object, customer_id: str, domain_id: str) -> ApplyRecordReader | None:
    """The reader for one partition: a lookup's ``for_domain``, or a store already bound to one
    partition; ``None`` when nothing usable is wired (ownership is then ``unrecorded``)."""
    if records is None:
        return None
    if isinstance(records, ApplyRecordLookup):
        return records.for_domain(customer_id, domain_id)
    if isinstance(records, ApplyRecordReader):
        return records
    return None


def __getattr__(name: str) -> Any:
    """PEP 562 shim: the moved Cosmos lookup loads on first access (PRP-88 item 5)."""
    if name in _MOVED:
        return getattr(importlib.import_module(__name__ + "_cosmos"), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
