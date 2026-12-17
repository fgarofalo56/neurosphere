"""PRP-82 item 1b: the hosted deploy script's profile and search flags.

Offline: arguments are parsed, refused or mapped by the script's own static validation and
parameter builder. No az call, no network.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

GATES = Path(__file__).resolve().parents[3] / "scripts" / "gates"
SUB = "11111111-2222-3333-4444-555555555555"
TENANT = "cccccccc-0000-0000-0000-000000000001"
APP_ID = "bbbbbbbb-0000-0000-0000-000000000001"
_NET = f"/subscriptions/{SUB}/resourceGroups/h/providers/Microsoft.Network"

EVERYTHING_ON = (
    "--hosted-profile",
    "everything-on",
    "--data-mode",
    "real-tenant",
    "--customer-id",
    "contoso",
    "--copilot-endpoint",
    "https://example.invalid",
    "--copilot-mode",
    "approved_endpoint",
)


def _load() -> ModuleType:
    if str(GATES) not in sys.path:
        sys.path.insert(0, str(GATES))
    spec = importlib.util.spec_from_file_location(
        "hosted_demo_profile_cli_under_test", GATES / "hosted_demo.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["hosted_demo_profile_cli_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


mod = _load()


def _args(command: str, *extra: str) -> Any:
    argv = [
        command,
        "--subscription",
        SUB,
        "--operator",
        "tester",
        "--entra-tenant-id",
        TENANT,
        "--entra-client-id",
        APP_ID,
        *extra,
    ]
    return mod.build_parser().parse_args(argv)


def _without(flag: str, argv: tuple[str, ...]) -> tuple[str, ...]:
    """The argument list with ``flag`` and its value removed."""
    i = argv.index(flag)
    return argv[:i] + argv[i + 2 :]


def _values(command: str, tmp_path: Path, *extra: str) -> dict[str, Any]:
    args = _args(
        command,
        "--image-tag",
        "0.1.0-rc.5",
        "--integration-subnet-id",
        f"{_NET}/virtualNetworks/v/subnets/s",
        "--private-endpoint-subnet-id",
        f"{_NET}/virtualNetworks/v/subnets/p",
        "--cosmos-zone-id",
        f"{_NET}/privateDnsZones/z1",
        "--eventhubs-zone-id",
        f"{_NET}/privateDnsZones/z2",
        "--blob-zone-id",
        f"{_NET}/privateDnsZones/z3",
        "--webapps-zone-id",
        f"{_NET}/privateDnsZones/z4",
        "--budget-contact-emails",
        "ops@example.invalid",
        "--tag-owner",
        "tester",
        "--state-dir",
        str(tmp_path),
        *extra,
    )
    mod.validate_static(args)
    ctx = mod.Ctx(
        run_az=lambda _a: None,  # pyright: ignore[reportArgumentType]
        args=args,
        work_dir=tmp_path,
        backend_factory=lambda *_a, **_k: None,  # pyright: ignore[reportArgumentType]
    )
    return mod.infra_values(ctx)


@pytest.mark.parametrize("command", ["plan", "deploy"])
def test_defaults_are_baseline_fixture_empty(command: str) -> None:
    args = _args(command)
    assert args.hosted_profile == "baseline"
    assert args.search_provider == "fixture"
    assert args.search_service == ""


@pytest.mark.parametrize("command", ["plan", "deploy"])
def test_governance_profile_defaults_off_and_maps(command: str, tmp_path: Path) -> None:
    assert _args(command).governance_profile == "off"
    base = ("--data-mode", "demo", "--copilot-endpoint", "https://e.x")
    assert _values(command, tmp_path, *base)["governanceProfile"] == "off"
    on = _values(command, tmp_path, *base, "--governance-profile", "north-star")
    assert on["governanceProfile"] == "north-star"
    assert "governanceProfile" in mod.cm.GENERATED_PARAMS


@pytest.mark.parametrize("command", ["plan", "deploy"])
def test_retention_opt_in_defaults_to_no_policy_and_maps(command: str, tmp_path: Path) -> None:
    """Issue 560: bodies are kept only when the operator passes a number of days."""
    assert _args(command).interaction_content_retention_days == 0
    base = ("--data-mode", "demo", "--copilot-endpoint", "https://e.x")
    assert _values(command, tmp_path, *base)["interactionContentRetentionDays"] == 0
    on = _values(command, tmp_path, *base, "--interaction-content-retention-days", "90")
    assert on["interactionContentRetentionDays"] == 90
    assert "interactionContentRetentionDays" in mod.cm.GENERATED_PARAMS
    with pytest.raises(SystemExit):
        _args(command, "--interaction-content-retention-days", "-1")


def test_unknown_governance_profile_is_rejected_by_the_parser() -> None:
    with pytest.raises(SystemExit) as exc:
        _args("plan", "--governance-profile", "on")
    assert exc.value.code == 2


def test_new_names_are_generated_params() -> None:
    for name in ("hostedProfile", "searchProvider", "searchService"):
        assert name in mod.cm.GENERATED_PARAMS


def test_defaults_map_to_the_template_defaults(tmp_path: Path) -> None:
    values = _values("plan", tmp_path, "--data-mode", "demo", "--copilot-endpoint", "https://e.x")
    assert set(values) == set(mod.cm.GENERATED_PARAMS)
    assert values["hostedProfile"] == "baseline"
    assert values["searchProvider"] == "fixture"
    assert values["searchService"] == ""


@pytest.mark.parametrize("command", ["plan", "deploy"])
def test_each_flag_parses_and_maps(command: str, tmp_path: Path) -> None:
    values = _values(
        command,
        tmp_path,
        *EVERYTHING_ON,
        "--search-provider",
        "azure",
        "--search-service",
        "srch-nsdemo",
    )
    assert values["hostedProfile"] == "everything-on"
    assert values["searchProvider"] == "azure"
    assert values["searchService"] == "srch-nsdemo"
    assert values["dataMode"] == "real-tenant"
    assert values["customerId"] == "contoso"


def test_baseline_with_demo_data_is_accepted() -> None:
    mod.validate_static(_args("plan", "--data-mode", "demo"))


def test_everything_on_with_all_requirements_is_accepted() -> None:
    mod.validate_static(_args("plan", *EVERYTHING_ON))
    mod.validate_static(_args("deploy", *EVERYTHING_ON))


@pytest.mark.parametrize("bad", ["profile", "EVERYTHING-ON", ""])
def test_unknown_profile_is_rejected_by_the_parser(bad: str) -> None:
    with pytest.raises(SystemExit) as exc:
        _args("plan", "--hosted-profile", bad)
    assert exc.value.code == 2


def test_unknown_search_provider_is_rejected_by_the_parser() -> None:
    with pytest.raises(SystemExit) as exc:
        _args("plan", "--search-provider", "bing")
    assert exc.value.code == 2


@pytest.mark.parametrize(
    ("drop", "message"),
    [
        ("--data-mode", "--data-mode"),
        ("--customer-id", "--customer-id"),
        ("--copilot-endpoint", "--copilot-endpoint"),
        ("--copilot-mode", "--copilot-mode"),
    ],
)
@pytest.mark.parametrize("command", ["plan", "deploy"])
def test_everything_on_refuses_each_missing_requirement(
    command: str, drop: str, message: str
) -> None:
    with pytest.raises(mod.RefusedError, match=message):
        mod.validate_static(_args(command, *_without(drop, EVERYTHING_ON)))


def test_everything_on_refuses_demo_data_mode() -> None:
    argv = (*_without("--data-mode", EVERYTHING_ON), "--data-mode", "demo")
    with pytest.raises(mod.RefusedError, match="real-tenant"):
        mod.validate_static(_args("plan", *argv))


def test_everything_on_refuses_the_synthetic_customer() -> None:
    argv = (*_without("--customer-id", EVERYTHING_ON), "--customer-id", "synthco")
    with pytest.raises(mod.RefusedError):
        mod.validate_static(_args("plan", *argv))


def test_everything_on_refuses_a_disabled_copilot_mode() -> None:
    argv = (*_without("--copilot-mode", EVERYTHING_ON), "--copilot-mode", "disabled")
    with pytest.raises(mod.RefusedError, match="--copilot-mode"):
        mod.validate_static(_args("plan", *argv))


def test_azure_search_needs_a_service() -> None:
    with pytest.raises(mod.RefusedError, match="--search-service"):
        mod.validate_static(_args("plan", "--data-mode", "demo", "--search-provider", "azure"))


@pytest.mark.parametrize(
    "bad", ["srch.search.windows.net", "https://srch", "a/b", "srch:443", "x.y"]
)
def test_search_service_must_be_a_name_only(bad: str) -> None:
    with pytest.raises(mod.RefusedError, match="name only"):
        mod.validate_static(
            _args(
                "plan",
                "--data-mode",
                "demo",
                "--search-provider",
                "azure",
                "--search-service",
                bad,
            )
        )


def test_azure_search_with_a_name_is_accepted() -> None:
    mod.validate_static(
        _args(
            "plan",
            "--data-mode",
            "demo",
            "--search-provider",
            "azure",
            "--search-service",
            "srch-nsdemo",
        )
    )
