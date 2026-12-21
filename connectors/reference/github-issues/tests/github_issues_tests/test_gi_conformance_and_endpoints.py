"""PRP-133 item 7 and AC "Only verified endpoints are coded".

The descriptor is built, write mode, Commercial only, and its fake-built connector passes the
SDK write profile. The source contains only the endpoints the verification file confirms, and
never a DELETE.
"""

from __future__ import annotations

import re
from pathlib import Path

from neurosphere_connector.contract_kit import check_write_connector_contract
from neurosphere_connector_github_issues import DESCRIPTOR
from neurosphere_connector_github_issues.live_check import EXIT_OPEN, EXIT_REFUSED, main

PACKAGE = Path(__file__).resolve().parents[2] / "neurosphere_connector_github_issues"
ROOT = Path(__file__).resolve().parents[5]
VERIFIED_PATHS = {
    "/repos/{self._repository}/issues",
    "/repos/{self._repository}/issues/{number}",
    "/repos/{self._repository}/issues/{number}/comments",
    "/search/issues",
}


def test_descriptor_is_built_for_commercial_write() -> None:
    assert DESCRIPTOR.kind == "github_issues"
    assert DESCRIPTOR.mode == "write" and DESCRIPTOR.status == "built"
    assert DESCRIPTOR.supported_clouds == ("commercial",)
    assert DESCRIPTOR.allowed_hosts == ("api.github.com",)
    assert DESCRIPTOR.build is None
    assert (ROOT / DESCRIPTOR.verification_file).is_file()


async def test_conformance_factory_passes_the_write_profile() -> None:
    connector = DESCRIPTOR.conformance_factory()
    assert await check_write_connector_contract(connector) == []


def test_only_verified_endpoints_are_coded() -> None:
    source = (PACKAGE / "client.py").read_text(encoding="utf-8")
    paths = set(re.findall(r'f?"(/(?:repos|search)[^"]*)"', source))
    assert paths == VERIFIED_PATHS
    methods = set(re.findall(r'"(GET|POST|PATCH|PUT|DELETE)"', source))
    assert methods == {"GET", "POST", "PATCH"}
    for module in PACKAGE.glob("*.py"):
        text = module.read_text(encoding="utf-8")
        assert '"DELETE"' not in text and ".delete(" not in text, module.name
    verification = (ROOT / DESCRIPTOR.verification_file).read_text(encoding="utf-8")
    for documented in (
        "POST /repos/{owner}/{repo}/issues",
        "GET /repos/{owner}/{repo}/issues/{issue_number}",
        "PATCH /repos/{owner}/{repo}/issues/{issue_number}",
        "POST /repos/{owner}/{repo}/issues/{issue_number}/comments",
        "GET /search/issues",
    ):
        assert documented in verification


def test_live_check_refuses_without_approval(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("NS_LIVE_APPROVED", raising=False)
    assert main(["--private-repository", "example-org/ns-tickets"]) == EXIT_REFUSED
    assert "no connection was attempted" in capsys.readouterr().out


def test_live_check_needs_a_named_private_repository(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("NS_LIVE_APPROVED", "1")
    assert main(["--budget-cap-usd", "0", "--operator", "ops-1"]) == EXIT_REFUSED
    args = ["--budget-cap-usd", "0", "--private-repository", "example-org/ns-tickets"]
    assert main([*args, "--operator", "ops-1"]) == EXIT_OPEN
    out = capsys.readouterr().out
    assert "creates one test issue" in out and "closes it" in out
