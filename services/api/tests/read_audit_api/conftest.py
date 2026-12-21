"""Make the shared API test packages (``authz``, ``ui_adapters_api``) importable from here, and the
map, replay and report harnesses by module name (their directories have no ``__init__.py``)."""

import sys
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]
for _path in (_TESTS, _TESTS / "map", _TESTS / "replay", _TESTS / "reports"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
