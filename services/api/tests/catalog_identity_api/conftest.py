"""PRP-118 catalog identity API tests: the catalog harness and the shared API test packages on
``sys.path``. This directory has no ``__init__.py`` (unique basenames, imported by module name)."""

import sys
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]
for _path in (_TESTS, _TESTS / "catalog", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
