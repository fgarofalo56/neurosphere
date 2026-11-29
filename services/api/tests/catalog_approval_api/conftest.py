"""Make shared API harnesses importable without relying on sibling test collection.

The authz, runtime_api and runtime_planes harnesses live under the API test directory.
"""

import sys
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
