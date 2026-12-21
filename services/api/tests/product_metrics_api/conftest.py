"""Make the shared harnesses importable from here (the copilot and action-plane test directories
have no ``__init__.py``; the authz and ui-adapter packages sit one level up)."""

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_API_TESTS = _HERE.parent
_REPO_TESTS = _HERE.parents[3] / "tests"
for _path in (
    _REPO_TESTS,
    _API_TESTS / "copilot_api",
    _API_TESTS / "actions_api",
    _API_TESTS / "reports",
    _API_TESTS,
):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
