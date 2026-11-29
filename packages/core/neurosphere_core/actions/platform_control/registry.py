"""``PlatformControlHandlers``: one handler per action kind (PRP-108 item 1).

The worker's ``platform-control`` connector (item 3) holds one registry and dispatches each call
by the intent's action kind. A kind registered twice is refused at registration, so two handlers
can never both claim one kind; a kind or target entity type no handler serves is
``action_kind_mismatch``.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from neurosphere_core.actions.errors import ActionValidationError
from neurosphere_core.actions.platform_control.protocol import (
    ACTION_KIND_MISMATCH,
    PlatformControlHandler,
)

__all__ = ["DuplicateHandlerError", "PlatformControlHandlers"]


class DuplicateHandlerError(ValueError):
    """Two handlers claim the same action kind."""


class PlatformControlHandlers:
    """Action kind -> :class:`PlatformControlHandler`."""

    def __init__(self, handlers: Iterable[PlatformControlHandler] = ()) -> None:
        self._by_kind: dict[str, PlatformControlHandler] = {}
        for handler in handlers:
            self.register(handler)

    def register(self, handler: PlatformControlHandler) -> None:
        """Add ``handler`` for every kind it declares; any kind already taken is refused and
        nothing is added."""
        kinds = frozenset(handler.action_kinds)
        if not kinds or not frozenset(handler.entity_types):
            raise ValueError("a handler must declare at least one action kind and entity type")
        taken = sorted(kinds & self._by_kind.keys())
        if taken:
            raise DuplicateHandlerError(f"action kind already registered: {', '.join(taken)}")
        for kind in kinds:
            self._by_kind[kind] = handler

    def get(self, action_kind: str) -> PlatformControlHandler | None:
        return self._by_kind.get(action_kind)

    def require(self, action_kind: str, entity_type: str) -> PlatformControlHandler:
        """The handler for ``action_kind`` that changes ``entity_type``, else
        ``action_kind_mismatch``."""
        handler = self._by_kind.get(action_kind)
        if handler is None or entity_type not in handler.entity_types:
            raise ActionValidationError(
                ACTION_KIND_MISMATCH, "no platform-control handler serves this kind and target"
            )
        return handler

    @property
    def action_kinds(self) -> frozenset[str]:
        return frozenset(self._by_kind)

    @property
    def entity_types(self) -> frozenset[str]:
        return frozenset(t for h in self._by_kind.values() for t in h.entity_types)

    def __contains__(self, action_kind: object) -> bool:
        return action_kind in self._by_kind

    def __iter__(self) -> Iterator[str]:
        return iter(sorted(self._by_kind))

    def __len__(self) -> int:
        return len(self._by_kind)
