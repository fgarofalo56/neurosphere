"""Conformance of the ``vertex`` kind (PRP-95 item 4). Recorded transport only."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from neurosphere_core.copilot.models import resolve_adapters

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model_support import HOSTS, CompatibleHarness, checks, config, recording


@pytest.mark.parametrize("name", checks.CHECKS)
async def test_conformance(name: str) -> None:
    await checks.CHECKS[name](CompatibleHarness("vertex"))


async def test_request_shape_and_default_scope() -> None:
    harness = CompatibleHarness("vertex")
    adapter, sent = harness.adapter("tool_call")
    request = checks.load_conversation("tool_call").request
    assert [e async for e in adapter.stream(request)]
    assert sent[0] == recording("tool_call", "vertex")["request_body"]
    assert str(harness.requests[0].url) == f"https://{HOSTS['vertex']}/v1/chat/completions"
    assert harness.tokens.scopes == [("https://www.googleapis.com/auth/cloud-platform",)]
    assert adapter.descriptor.kind == "vertex"


def test_shipped_matrix_has_no_row_so_vertex_is_disabled_with_a_reason() -> None:
    entries = resolve_adapters(
        cloud="commercial",
        region="us-central1",
        configs=[config("vertex", model_feature="model_example")],
        platform="gcp",
        approved_hosts=(HOSTS["vertex"],),
    )
    vertex = next(e for e in entries if e.kind == "vertex")
    assert not vertex.enabled
    assert vertex.reason_code == "not_verified"
