"""PRP-82 item 2: owner decision D20 pinned for the everything-on profile (offline).

The hosted profile is real-tenant only: demo data and the synthetic customer id are refused by
``fail()`` guards in ``infra/demo/main.bicep`` (they fire at what-if or deploy; ``bicep snapshot``
is the offline stand-in). The committed ``.bicepparam`` files may never select the profile
together with demo data or the synthetic customer.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from .conftest import (
    DEMO_BASE,
    DEMO_MAIN,
    EVERYTHING_ON,
    ROOT,
    SnapshotFailedError,
    requires_snapshot,
    snapshot,
)

SYNTHETIC_CUSTOMER = "synthco"
PROFILE_LINE = re.compile(r"^\s*param\s+hostedProfile\s*=\s*'everything-on'", re.MULTILINE)


def _param_value(text: str, name: str) -> str | None:
    found = re.search(rf"^\s*param\s+{name}\s*=\s*'([^']*)'", text, re.MULTILINE)
    return found.group(1) if found else None


@requires_snapshot
@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"dataMode": "'demo'"}, "demo data is never hosted"),
        ({"customerId": f"'{SYNTHETIC_CUSTOMER}'"}, "never the synthetic synthco"),
    ],
    ids=["demo-data-mode", "synthetic-customer"],
)
def test_everything_on_refuses_demo_data_and_the_synthetic_customer(
    scratch_dir: Path, override: dict[str, str], message: str
) -> None:
    params = {**DEMO_BASE, **EVERYTHING_ON, **override}
    name = "d20_" + re.sub(r"\W+", "_", message)
    with pytest.raises(SnapshotFailedError) as raised:
        snapshot(scratch_dir, DEMO_MAIN, params, name)
    assert "hostedProfile everything-on" in str(raised.value)
    assert message in str(raised.value)


@requires_snapshot
def test_everything_on_accepts_a_real_tenant_with_its_own_customer(scratch_dir: Path) -> None:
    params = {**DEMO_BASE, **EVERYTHING_ON}
    assert params["dataMode"] == "'real-tenant'"
    assert params["customerId"] != f"'{SYNTHETIC_CUSTOMER}'"
    assert params["copilotMode"] == "'approved_endpoint'"
    assert params["copilotEndpoint"] != "''"
    resources = snapshot(scratch_dir, DEMO_MAIN, params, "d20_real_tenant_ok")
    assert any(res["type"] == "Microsoft.Web/sites" for res in resources)


def test_no_committed_param_file_selects_the_profile_with_demo_or_synthetic_values() -> None:
    files = sorted((ROOT / "infra").rglob("*.bicepparam"))
    assert files, "expected bicepparam files under infra/"
    for path in files:
        text = path.read_text(encoding="utf-8")
        if not PROFILE_LINE.search(text):
            continue
        assert _param_value(text, "dataMode") == "real-tenant", (
            path.name,
            "everything-on needs dataMode real-tenant (D20)",
        )
        customer = _param_value(text, "customerId")
        assert customer not in (None, "", SYNTHETIC_CUSTOMER), (
            path.name,
            "everything-on needs a customerId that is not synthco (D20)",
        )
