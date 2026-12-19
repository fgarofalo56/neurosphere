"""``ConnectorDescriptor.token_scopes`` and ``RunContext.tokens`` (PRP-117 clarification 19)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

import pytest
from neurosphere_connector import (
    ConnectorDescriptor,
    NoTokens,
    RunContext,
    TokenRefusedError,
    TokenSource,
    not_built_descriptor,
)


def _make(**overrides: Any) -> ConnectorDescriptor:
    base = not_built_descriptor(
        kind="demo_kind", display_name="Demo", package_dir="demo", owner_prp="PRP-1"
    )
    fields: dict[str, Any] = {
        "kind": base.kind,
        "display_name": base.display_name,
        "mode": base.mode,
        "status": base.status,
        "not_built_reason": base.not_built_reason,
        "verification_file": base.verification_file,
        "supported_clouds": base.supported_clouds,
        "allowed_hosts": base.allowed_hosts,
        "settings": {},
        "default_interval_seconds": 600,
        "min_interval_seconds": 60,
        "emits_events": False,
        "credential_kinds": (),
        "build": base.build,
        "conformance_factory": base.conformance_factory,
    }
    fields.update(overrides)
    return ConnectorDescriptor(**fields)


def test_token_scopes_default_empty_and_scaffolds_still_build() -> None:
    assert _make().token_scopes == ()
    scaffold = not_built_descriptor(
        kind="demo_kind", display_name="Demo", package_dir="demo", owner_prp="PRP-1"
    )
    assert scaffold.token_scopes == ()


def test_valid_scopes_are_accepted() -> None:
    scopes = (
        "https://graph.microsoft.com/.default",
        "https://api.securitycenter.microsoft.com/.default",
        # PRP-121: an Entra resource named by its application id (Azure Databricks).
        "2ff814a6-3304-4ab8-85cb-cd0e6f879c1d/.default",
    )
    assert _make(token_scopes=scopes).token_scopes == scopes


@pytest.mark.parametrize(
    "scopes",
    [
        ("https://graph.microsoft.com/*",),
        ("https://*.microsoft.com/.default",),
        ("http://graph.microsoft.com/.default",),
        ("https://graph.microsoft.com/",),
        ("https://graph.microsoft.com/.default", "https://graph.microsoft.com/.default"),
        ("https://localhost/.default",),
        ("https://10.0.0.1/.default",),
        ("https://Graph.microsoft.com/.default",),
        ("https://user@graph.microsoft.com/.default",),
        ("https://graph.microsoft.com:443/.default",),
        ("https://graph.microsoft.com/other/.default",),
        ("2FF814A6-3304-4AB8-85CB-CD0E6F879C1D/.default",),
        ("2ff814a6-3304-4ab8-85cb-cd0e6f879c1d/x/.default",),
        ("2ff814a6-3304-4ab8-85cb-cd0e6f879c1d",),
        ("",),
    ],
)
def test_bad_scopes_are_refused_at_construction(scopes: tuple[str, ...]) -> None:
    with pytest.raises(ValueError):
        _make(token_scopes=scopes)


def _ctx(**extra: Any) -> RunContext:
    sink: Any = object()
    return RunContext(
        config=cast("Any", object()),
        credentials=cast("Any", object()),
        http=cast("Any", sink),
        usage=sink,
        inventory=sink,
        events=sink,
        pseudonymize=sink,
        clock=lambda: datetime(2026, 1, 1, tzinfo=UTC),
        **extra,
    )


async def test_run_context_tokens_default_refuses_every_scope() -> None:
    ctx = _ctx()
    assert isinstance(ctx.tokens, NoTokens)
    assert isinstance(ctx.tokens, TokenSource)
    with pytest.raises(TokenRefusedError) as info:
        await ctx.tokens.get("https://graph.microsoft.com/.default")
    assert info.value.reason == "connector_credential_unavailable"
    assert "graph" not in str(info.value)
