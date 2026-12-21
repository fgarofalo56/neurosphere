"""Make the copilot and action-plane harnesses importable (their directories have no
``__init__.py``) and expose the authz suite world fixtures used by the usage privacy suite."""

import sys
from pathlib import Path

_API_TESTS = Path(__file__).resolve().parents[3] / "services" / "api" / "tests"
for _path in (_API_TESTS / "copilot_api", _API_TESTS / "actions_api", _API_TESTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# Fixtures of the authz suite (the deployments world and the chargeback and metrics installs).
from security.authz.conftest import world  # noqa: E402,F401  # pyright: ignore[reportMissingImports]
from security.authz.test_chargeback_and_metrics import suite  # noqa: E402,F401  # pyright: ignore[reportMissingImports]
