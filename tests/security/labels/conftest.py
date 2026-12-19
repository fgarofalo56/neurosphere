"""PRP-120 customer label security suite: put the worker label world
(``services/workers/tests/projections_labels``, which needs ``connector_runner_role``) and the
Purview connector fakes (``connectors/reference/purview/tests/purview_tests``) on ``sys.path``."""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
for _path in (
    _ROOT / "services/workers/tests",
    _ROOT / "connectors/reference/purview/tests",
):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
