"""PRP-133 ACs "Repository allowlist" (host and Government rule) and item 7 registration."""

from __future__ import annotations

import logging

import pytest
from neurosphere_connector.write import WriteTargetRegistry
from neurosphere_connector_github_issues import (
    TicketsGithubSettings,
    build_ticket_targets,
    resolve_target,
)
from neurosphere_core.incidents.ticketing.settings import console_base

from .gi_fakes import REPOSITORY, VAULT_REF, FakeGitHub, StaticReader

BASE = {"enabled": True, "repository": REPOSITORY, "credential_uri": VAULT_REF}


def _settings(**overrides: object) -> TicketsGithubSettings:
    return TicketsGithubSettings.model_validate({**BASE, **overrides})


@pytest.mark.parametrize(
    ("host", "server", "base"),
    [
        ("api.github.com", False, "https://api.github.com"),
        ("api.octocorp.ghe.com", False, "https://api.octocorp.ghe.com"),
        ("ghes.example.test", True, "https://ghes.example.test/api/v3"),
    ],
)
def test_documented_hosts(host: str, server: bool, base: str) -> None:
    target = resolve_target(_settings(host=host, enterprise_server=server), cloud="commercial")
    assert not isinstance(target, str)
    assert target.base_url == base and target.host == host


@pytest.mark.parametrize(
    ("host", "server"),
    [
        ("ghes.example.test", False),  # an unknown host needs the server flag
        ("api.github.com", True),  # GitHub.com is not a server
        ("api.github.com.evil.test", False),  # no substring match
        ("evilapi.github.com", True),
        ("https://api.github.com", False),
        ("api.github.com/path", False),
    ],
)
def test_other_hosts_are_refused(host: str, server: bool) -> None:
    target = resolve_target(_settings(host=host, enterprise_server=server), cloud="commercial")
    assert target == "ticket_host_invalid"


def test_government_refuses_and_never_reroutes() -> None:
    assert resolve_target(_settings(), cloud="government") == "ticket_host_outside_cloud"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"enabled": False}, "tickets_github_disabled"),
        ({"repository": None}, "tickets_github_repository_unconfigured"),
        ({"repository": "no-slash"}, "tickets_github_repository_unconfigured"),
        ({"credential_uri": None}, "tickets_github_credential_unconfigured"),
        (
            {"credential_uri": "https://example.test/secret"},
            "tickets_github_credential_unconfigured",
        ),
        (
            {"credential_uri": "https://example-vault.vault.usgovcloudapi.net/secrets/x"},
            "tickets_github_credential_unconfigured",
        ),
    ],
)
def test_incomplete_settings_name_a_reason(overrides: dict[str, object], reason: str) -> None:
    assert resolve_target(_settings(**overrides), cloud="commercial") == reason


def test_registration_skips_with_a_logged_reason_code(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    registry = WriteTargetRegistry()
    names = build_ticket_targets(registry, cloud="government", settings=_settings())
    assert names == () and registry.names() == ()
    assert "ticket_host_outside_cloud" in caplog.text
    assert VAULT_REF not in caplog.text and REPOSITORY not in caplog.text


def test_disabled_registers_nothing_silently(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    registry = WriteTargetRegistry()
    assert (
        build_ticket_targets(registry, cloud="commercial", settings=_settings(enabled=False)) == ()
    )
    assert caplog.text == ""


def test_registration_once() -> None:
    registry = WriteTargetRegistry()
    fake = FakeGitHub()
    kwargs = {
        "cloud": "commercial",
        "settings": _settings(),
        "secret_reader": StaticReader(),
        "transport": fake.transport(),
    }
    assert build_ticket_targets(registry, **kwargs) == ("github-issues",)  # type: ignore[arg-type]
    assert build_ticket_targets(registry, **kwargs) == ()  # type: ignore[arg-type]
    assert registry.names() == ("github-issues",)


def test_console_base(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NS_TICKETS_CONSOLE_URL", raising=False)
    assert console_base() == ""
    monkeypatch.setenv("NS_TICKETS_CONSOLE_URL", "https://console.example.test/")
    assert console_base() == "https://console.example.test"
    monkeypatch.setenv("NS_TICKETS_CONSOLE_URL", "https://user:pw@console.example.test")
    with pytest.raises(ValueError):
        console_base()
