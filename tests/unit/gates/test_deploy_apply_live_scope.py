"""PRP-55 live runner: the operator scope must validate against the identity-scope contract.

The first live run (PRP-66 item 3, 2026-12-07) stopped before any Azure call because the scope
timestamps came from ``isoformat()`` (``+00:00``) and the contract requires a ``Z`` suffix.
No network: this only builds the payload and validates it.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType

from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "gates" / "deploy_apply_live.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("deploy_apply_live_scope_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_scope_payload_validates_against_the_contract() -> None:
    mod = _load()
    now = datetime(2026, 12, 8, 2, 42, 23, 112016, tzinfo=UTC)
    scope = ContractScope.model_validate(mod.scope_payload("commercial", "live-operator", now))
    assert scope.customer_id == "live-operator"


def test_scope_timestamps_are_utc_z_whole_seconds() -> None:
    mod = _load()
    now = datetime(2026, 12, 7, 21, 0, 5, 999999, tzinfo=timezone(timedelta(hours=-5)))
    payload = mod.scope_payload("commercial", "live-operator", now)
    assert payload["derived_at"] == "2026-12-08T02:00:05Z"
    assert payload["expires_at"] == "2026-12-08T02:15:05Z"
