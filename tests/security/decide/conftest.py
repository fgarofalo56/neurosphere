"""PRP-114 security suite: put the decision API harness (``decide_api_harness``) on ``sys.path``
and keep the composition environment clean."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

_HARNESS = (
    Path(__file__).resolve().parents[3] / "services" / "api" / "tests" / "governance_decide_api"
)
if str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))

_PREFIXES = ("NS_AUTH_", "NS_STORE_", "NS_COSMOS_", "NS_GOVPOLICY_", "NS_GOVERNANCE_DECIDE_")
_NAMES = ("NS_CLOUD", "NS_INGEST_PRODUCERS_FILE")


@pytest.fixture(autouse=True)
def _clean_composition_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in sorted(os.environ):
        if name.startswith(_PREFIXES) or name in _NAMES:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NS_ENV", "local")
