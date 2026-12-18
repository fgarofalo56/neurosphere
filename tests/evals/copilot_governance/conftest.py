"""Put the shared copilot harness directory on ``sys.path`` (PRP-116 item 6).

Same arrangement as ``tests/evals/copilot_groundedness``: the harnesses under
``services/api/tests`` are not installable packages, so only their paths go on ``sys.path``. This
folder has no ``__init__.py``; its modules carry a ``gov_eval_`` prefix so their names stay unique
in one pytest session.
"""

from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_API_TESTS = _HERE.parents[2] / "services" / "api" / "tests"
for _path in (_HERE, _API_TESTS / "actions_api", _API_TESTS / "copilot_api"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
