"""The shared fake container, plus what the estate stores need beyond it (PRP-117 item 4).

``hitl_cosmos.fake_container.FakeContainer`` already models partition keys, create-only
``create_item``, ETag-checked ``replace_item`` and a small SQL subset. This subclass adds:

* ``execute_item_batch``: an all-or-nothing batch of ``replace`` (with ``if_match_etag``),
  ``upsert`` and ``create`` operations in ONE partition. A failing operation raises
  ``CosmosBatchOperationError`` with its index and status and applies nothing. What it does NOT
  model: the 100-operation and 2 MB batch limits, the 424 status of the operations after the
  failing one, and request-unit charges.
* ``interleave``: queue callbacks that run just BEFORE the next write (create, replace, batch), to
  put a second replica's write between a store's read and its conditional write. This is the only
  way to make a lost optimistic-concurrency race deterministic on a single event loop.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from azure.cosmos.exceptions import CosmosBatchOperationError
from hitl_cosmos.fake_container import FakeContainer  # pyright: ignore[reportMissingImports]

__all__ = ["EstateFakeContainer"]


class EstateFakeContainer(FakeContainer):
    def __init__(self, partition_paths: tuple[str, ...] = ("/customer_id",)) -> None:
        super().__init__(partition_paths)
        self.hooks: list[Callable[[], Awaitable[object]]] = []
        self.batches = 0
        self._running = False

    def interleave(self, *hooks: Callable[[], Awaitable[object]]) -> None:
        self.hooks.extend(hooks)

    async def _before_write(self) -> None:
        if self.hooks and not self._running:
            hook = self.hooks.pop(0)
            self._running = True  # the other replica's own writes do not trigger the next hook
            try:
                await hook()
            finally:
                self._running = False

    async def create_item(self, body: dict[str, Any]) -> dict[str, Any]:
        await self._before_write()
        return await super().create_item(body)

    async def replace_item(self, item: str, body: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        await self._before_write()
        return await super().replace_item(item, body, **kwargs)

    async def execute_item_batch(
        self, *, batch_operations: Sequence[Any], partition_key: Any
    ) -> list[dict[str, Any]]:
        await self._before_write()
        self._enter("execute_item_batch")
        self.batches += 1
        pk = self._pk_arg(partition_key)
        staged = dict(self.docs)
        results: list[dict[str, Any]] = []
        for index, op in enumerate(batch_operations):
            kind, args = op[0], op[1]
            options = op[2] if len(op) > 2 else {}
            body = args[-1]
            assert self._pk_of(body) == pk, "a batch is single-partition"
            slot = (pk, body["id"])
            current = staged.get(slot)
            status = 0
            if kind == "create" and current is not None:
                status = 409
            elif kind == "replace" and current is None:
                status = 404
            elif kind == "replace" and options.get("if_match_etag") != current["_etag"]:  # type: ignore[index]
                status = 412
            if status:
                raise CosmosBatchOperationError(
                    error_index=index,
                    headers={},
                    status_code=status,
                    message="batch failed",
                    operation_responses=[],
                )
            staged[slot] = self._stamp(body)
            results.append({"statusCode": 200, "eTag": staged[slot]["_etag"]})
        self.docs = staged
        return results
