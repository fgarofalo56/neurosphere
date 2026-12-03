"""Governance trail API tests (PRP-109 item 2): clean composition env, harness on ``sys.path``.

The directory is a package (unique name ``governance_trail``) with unique test basenames, so it
cannot shadow another suite; the PRP-105 governance harness is imported by module name.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_TESTS = _HERE.parent
for _path in (_TESTS, _HERE, _TESTS / "governance_policy_api"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

_PREFIXES = (
    "NS_AUTH_",
    "NS_STORE_",
    "NS_CORS_",
    "NS_COSMOS_",
    "NS_REVOCATION_",
    "NS_GATEWAY_",
    "NS_GOVPOLICY_",
)
_NAMES = ("NS_CLOUD", "NS_INGEST_PRODUCERS_FILE", "NS_SCAN_ENABLED", "NS_MCP_RESOURCE_SERVER_URL")


@pytest.fixture(autouse=True)
def _clean_composition_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in sorted(os.environ):
        if name.startswith(_PREFIXES) or name in _NAMES:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NS_ENV", "local")
