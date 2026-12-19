"""PRP-118 identity collection security suite: put the worker identity world
(``services/workers/tests/projections_identity``) and the connector fakes
(``connectors/reference/entra-identity/tests/entra_identity_tests``) on ``sys.path``."""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
for _path in (
    _ROOT / "services/workers/tests",
    _ROOT / "connectors/reference/entra-identity/tests",
):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
