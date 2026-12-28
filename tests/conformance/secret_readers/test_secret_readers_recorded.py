"""Every secret reader against the shared contract, on recorded transports and a temporary mount."""

from __future__ import annotations

from pathlib import Path

import pytest
from cloudauth_support import capture_everything  # pyright: ignore[reportMissingImports]
from secret_reader_cases import CASES  # pyright: ignore[reportMissingImports]
from secret_reader_checks import CHECKS, Check  # pyright: ignore[reportMissingImports]


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
@pytest.mark.parametrize("kind", sorted(CASES))
async def test_contract(
    kind: str, check: Check, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    capture_everything(caplog)
    await check(CASES[kind](tmp_path), caplog)
