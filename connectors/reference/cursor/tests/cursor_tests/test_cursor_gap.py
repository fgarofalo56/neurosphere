"""Cursor stays a recorded GAP (PRP-123 item 4): not built, no network, no endpoint literals."""

from __future__ import annotations

import re
import socket
from dataclasses import replace
from pathlib import Path

import pytest
from neurosphere_connector import NotBuiltConnector
from neurosphere_connector.contract_kit import check_connector_contract
from neurosphere_connector_cursor import DESCRIPTOR, NOT_BUILT_REASON

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "neurosphere_connector_cursor"
VERIFICATION = ROOT.parents[2] / "docs" / "connectors" / "verification" / "cursor.md"


def test_descriptor_is_not_built_with_the_dated_reason() -> None:
    assert DESCRIPTOR.status == "not_built"
    assert DESCRIPTOR.not_built_reason == NOT_BUILT_REASON
    assert "no verifiable official documentation found" in NOT_BUILT_REASON.lower()
    assert "2026-12-19" in NOT_BUILT_REASON
    assert len(NOT_BUILT_REASON) <= 200
    assert DESCRIPTOR.allowed_hosts == ()
    assert DESCRIPTOR.settings == {}
    manifest = DESCRIPTOR.conformance_factory().manifest
    assert list(manifest.capabilities) == ["health_reporting"]


def test_the_package_holds_no_url_literal_and_no_http_client() -> None:
    for path in PACKAGE.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert re.search(r"https?://", text) is None, path.name
        assert "httpx" not in text and "requests" not in text and "urllib" not in text


def test_the_verification_file_records_the_gap() -> None:
    text = VERIFICATION.read_text(encoding="utf-8")
    assert "GAP" in text
    assert "not found" in text
    assert "2026-12-19" in text


async def test_collect_makes_no_network_call(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: object, **_k: object) -> None:
        raise AssertionError("no socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    connector = DESCRIPTOR.conformance_factory()
    assert isinstance(connector, NotBuiltConnector)
    assert await check_connector_contract(connector) == []


async def test_a_broken_variant_is_rejected_by_the_kit() -> None:
    class NoHealth(NotBuiltConnector):
        health = None  # type: ignore[assignment]

    manifest = DESCRIPTOR.conformance_factory().manifest
    broken = replace(DESCRIPTOR, conformance_factory=lambda: NoHealth(manifest))
    codes = {v.code for v in await check_connector_contract(broken.conformance_factory())}
    assert "health_missing" in codes
