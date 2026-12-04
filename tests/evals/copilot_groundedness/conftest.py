"""Make the shared copilot harnesses and this folder's helpers importable (PRP-80 item 5).

Same arrangement as ``tests/e2e/copilot/conftest.py``: the harness directories under
``services/api/tests`` are not installable packages, so only their paths go on ``sys.path``
(done in ``groundedness_paths``, which the transcript generator shares). This folder has no
``__init__.py``, so its own modules are importable by name too. No compose fixture is imported:
the groundedness run never touches docker or the network.

The ``replayed`` fixture replays all 100 transcripts once per session; the offline run and the
negative control both read it, so the engine runs 100 turns, not 200.
"""

from __future__ import annotations

import asyncio

import groundedness_paths  # noqa: F401  (the import is the effect)
import pytest
from groundedness_runner import ReplaySet, replay_all


@pytest.fixture(scope="session")
def replayed() -> ReplaySet:
    return asyncio.run(replay_all())
