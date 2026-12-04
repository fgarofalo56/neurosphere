"""PRP-80 item 6: the live groundedness run (operator only; deselected by default).

Refuses (skips with an ``OPEN:`` reason) unless ``NS_LIVE_APPROVED=1`` and the approved-endpoint
copilot configuration is complete and enabled by the capability matrix. When it runs it sends all
100 questions through the real engine and tools to the real configured model (paid calls), judges
them with the same judge as the offline run and writes dated evidence under
``docs/evidence/copilot-groundedness/``. It records the pass rate against the >90 % target and
does not assert it (clarification 6); it fails only on harness errors.
"""

from __future__ import annotations

import asyncio
import os
from datetime import date

import pytest
from groundedness_live import refusal_reason, run_live, write_evidence

pytestmark = pytest.mark.live


def test_live_groundedness_records_evidence() -> None:
    environ = dict(os.environ)
    reason = refusal_reason(environ)
    if reason is not None:
        pytest.skip(reason)
    results, meta = asyncio.run(run_live(environ, date.today()))
    folder = write_evidence(results, meta)
    assert len(results) == 100
    assert (folder / "results.json").is_file()
    assert (folder / "README.md").is_file()
