"""Constants and ids shared by the outbox stores and their Cosmos twin (PRP-88 item 5 leaf)."""

from __future__ import annotations

import hashlib
from typing import Final

DEFAULT_SETTLE_SECONDS: Final = 5
_MAX_CHECKPOINT_ATTEMPTS: Final = 5


def _checkpoint_id(sink: str) -> str:
    return "ckpt-" + hashlib.sha256(sink.encode()).hexdigest()[:40]
