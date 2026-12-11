"""Id helper shared by the runtime checkpoint store and its Cosmos twin (PRP-88 item 5 leaf)."""

from __future__ import annotations

import hashlib


def _runtime_checkpoint_id(partition_key: str) -> str:
    # "rt-" keeps these documents apart from the outbox sink checkpoints ("ckpt-...") that share
    # the container.
    return "rt-" + hashlib.sha256(partition_key.encode()).hexdigest()[:40]
