"""The offline principal id tool prints the id the API derives at sign-in (issue #730)."""

from __future__ import annotations

import pytest
from neurosphere_api.admin.identity.principal_id import main

from .bootstrap_world import OWNER, SECOND, Deployment, Provider, configure


@pytest.mark.parametrize("kind", ["entra", "oidc"])
def test_the_printed_id_is_the_one_a_sign_in_has(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], kind: Provider
) -> None:
    configure(monkeypatch, kind)
    deployment = Deployment(kind)
    given = {OWNER[kind]: deployment.owner, SECOND[kind]: deployment.second}
    if kind == "entra":
        given[OWNER[kind].upper()] = deployment.owner
    for subject, expected in given.items():
        assert main([subject]) == 0
        assert capsys.readouterr().out.strip() == expected


@pytest.mark.parametrize(
    ("kind", "subject", "changes", "reason"),
    [
        ("entra", "person@example.test", {}, "object_id_invalid"),
        ("entra", OWNER["entra"], {"NS_AUTH_TENANT_ID": "common"}, "tenant_id_invalid"),
        ("oidc", " padded", {}, "subject_invalid"),
        ("oidc", OWNER["oidc"], {"NS_AUTH_OIDC_ISSUER": ""}, "oidc_issuer_missing"),
        ("oidc", OWNER["oidc"], {"NS_AUTH_PROVIDER": "saml"}, "auth_settings_invalid"),
    ],
)
def test_it_refuses_without_repeating_the_input(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kind: Provider,
    subject: str,
    changes: dict[str, str],
    reason: str,
) -> None:
    configure(monkeypatch, kind)
    for name, value in changes.items():
        monkeypatch.setenv(name, value)
    assert main([subject]) == 1
    printed = capsys.readouterr()
    assert (printed.out, printed.err.strip()) == ("", f"error: {reason}")
