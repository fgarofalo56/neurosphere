"""Put the shared copilot harness directories on ``sys.path`` (PRP-80 item 5).

The harnesses under ``services/api/tests`` are not installable packages and have no
``__init__.py``; they are imported by module name. pytest reaches them through this folder's
``conftest.py``; the one-shot transcript generator runs outside pytest, so both import this module
first. Importing it twice is harmless.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_API_TESTS = HERE.parents[2] / "services" / "api" / "tests"

for _path in (
    HERE,
    _API_TESTS,
    _API_TESTS / "actions_api",
    _API_TESTS / "copilot_api",
    _API_TESTS / "reports",
):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
