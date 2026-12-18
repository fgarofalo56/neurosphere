"""Make the shared harnesses importable (no ``__init__.py`` in these test dirs).

* ``services/api/tests`` -- the PRP-06 authz harness;
* ``actions_api``, ``copilot_api`` and ``mcp_api`` -- the action-plane, copilot and MCP harnesses;
* ``governance_policy_api`` -- the PRP-105 composition (``compose_governance``);
* ``tests`` (repo root) -- the PRP-12 corpus some harnesses import.
"""

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_API_TESTS = _HERE.parent
_REPO_TESTS = _HERE.parents[3] / "tests"
for _path in (
    _REPO_TESTS,
    _API_TESTS / "governance_policy_api",
    _API_TESTS / "mcp_api",
    _API_TESTS / "actions_api",
    _API_TESTS / "reports",
    _API_TESTS / "copilot_api",
    _API_TESTS,
    _HERE,
):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import os  # noqa: E402

import pytest  # noqa: E402

_PREFIXES = (
    "NS_AUTH_",
    "NS_STORE_",
    "NS_CORS_",
    "NS_COSMOS_",
    "NS_REVOCATION_",
    "NS_GATEWAY_",
    "NS_GOVPOLICY_",
    "NS_TOOL_GUARD_",
)
_NAMES = ("NS_CLOUD", "NS_INGEST_PRODUCERS_FILE", "NS_SCAN_ENABLED", "NS_MCP_RESOURCE_SERVER_URL")


@pytest.fixture(autouse=True)
def _clean_composition_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in sorted(os.environ):
        if name.startswith(_PREFIXES) or name in _NAMES:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NS_ENV", "local")
