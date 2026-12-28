"""Issue #742: ``configure_authz`` cross-checks an ``OidcValidator`` like a ``JwtValidator``."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from neurosphere_api.authz import configure_authz
from neurosphere_api.mcp.server import factory
from neurosphere_core.auth.scope import ScopeDerivationConfig, ScopeDeriver
from neurosphere_core.cloud import CloudName
from neurosphere_core.errors import InvalidSchemaError

from .oidc_app import LABEL, compose_oidc, oidc_env

ENTRA_TENANT = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"


def _deriver(bound: ScopeDeriver, **changes: Any) -> ScopeDeriver:
    config = ScopeDerivationConfig(**{**bound.config.model_dump(), **changes})
    return ScopeDeriver(
        config,
        policy_repository=bound._repo,  # pyright: ignore[reportPrivateUsage]
        pseudonymizer=bound._pseudonymizer,  # pyright: ignore[reportPrivateUsage]
        revocation_checker=bound._revocation,  # pyright: ignore[reportPrivateUsage]
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"tenant_id": "another-label"},
        {"cloud": CloudName.GOVERNMENT},
        {"provider": "entra", "tenant_id": ENTRA_TENANT},
    ],
    ids=["tenant", "cloud", "provider"],
)
def test_an_oidc_validator_must_match_the_deriver(
    monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any]
) -> None:
    oidc_env(monkeypatch)
    state = compose_oidc().composed.app.state.authz
    assert state.scope_source.config.tenant_id == LABEL
    configure_authz(
        FastAPI(), authenticator=state.authenticator, scope_source=_deriver(state.scope_source)
    )
    with pytest.raises(InvalidSchemaError) as refused:
        configure_authz(
            FastAPI(),
            authenticator=state.authenticator,
            scope_source=_deriver(state.scope_source, **changes),
        )
    assert refused.value.reason == "config"
    assert LABEL not in str(refused.value)


def test_the_mcp_error_names_both_validators() -> None:
    settings: Any = SimpleNamespace()
    validator: Any = object()
    with pytest.raises(InvalidSchemaError, match="JwtValidator or an OidcValidator"):
        factory._check_validator(validator, settings)  # pyright: ignore[reportPrivateUsage]
