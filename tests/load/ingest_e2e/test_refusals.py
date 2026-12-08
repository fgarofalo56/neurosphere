"""Refusal rules and dry run of the ingest e2e runner (offline: no network, no locust)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, NoReturn

import pytest

from . import run_ingest_e2e as cli
from .profiles import is_loopback

FAKE_SECRET = "fake-probe-secret-for-test"
LOOPBACK = "http://127.0.0.1:8000"


def _boom(*_args: Any, **_kwargs: Any) -> NoReturn:
    raise AssertionError("a network or subprocess call was made")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HttpxEventPoster", "HttpxCatalogReader", "WebSocketMapFeed"):
        monkeypatch.setattr(cli, name, _boom)
    monkeypatch.setattr(cli, "run_locust", _boom)
    monkeypatch.setattr(cli, "default_run_command", _boom)
    monkeypatch.setattr(cli, "run_harness", _boom)
    monkeypatch.setattr(cli, "run_preflight", _boom)
    for name in (cli.LIVE_APPROVED_ENV, *cli.REQUIRED_ENV_NAMES):
        monkeypatch.delenv(name, raising=False)


def _set_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(cli.ENV_LOAD_CREDENTIALS, "[]")
    monkeypatch.setenv(cli.ENV_PROBE_PRODUCER_ID, "probe-producer")
    monkeypatch.setenv(cli.ENV_PROBE_PRODUCER_SECRET_NAME, FAKE_SECRET)
    monkeypatch.setenv(cli.ENV_READER_TOKEN, "fake-reader-token-for-test")


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("http://127.0.0.1:8000", True),
        ("http://localhost:8000", True),
        ("http://[::1]:8000", True),
        ("http://localhost.evil.example", False),
        ("http://127.0.0.1.evil.example", False),
        ("http://localhost@evil.example", False),
        ("https://evil.example/localhost", False),
        ("https://example.invalid", False),
    ],
)
def test_loopback_is_an_exact_hostname_match(host: str, expected: bool) -> None:
    assert is_loopback(host) is expected


def test_dry_run_prints_the_plan_and_makes_no_call(capsys: pytest.CaptureFixture[str]) -> None:
    # every client, locust and command runner is replaced by a bomb in the autouse fixture
    code = cli.main(["pilot-1k", "--host", LOOPBACK, "--dry-run"])
    assert code == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["profile"] == "pilot-1k" and plan["network_calls_made"] == 0
    assert plan["loopback"] is True and plan["would_refuse"] == []
    assert [s["label"] for s in plan["stages"]] == ["warm", "half", "full"]
    assert plan["sampling"]["replicas_cmd"] == "not supplied"
    assert plan["required_env_vars"] == list(cli.REQUIRED_ENV_NAMES)


def test_dry_run_never_prints_a_secret(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _set_tokens(monkeypatch)
    assert cli.main(["pilot-1k", "--host", LOOPBACK, "--dry-run"]) == 0
    out = capsys.readouterr()
    assert FAKE_SECRET not in out.out and FAKE_SECRET not in out.err


def test_dry_run_of_a_live_host_shows_what_would_be_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = cli.main(["pilot-1k", "--host", "https://example.invalid", "--dry-run"])
    assert code == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["loopback"] is False and len(plan["would_refuse"]) == 2


def test_enterprise_needs_a_named_environment_even_for_a_dry_run() -> None:
    assert cli.main(["enterprise-10k", "--host", LOOPBACK, "--dry-run"]) == 2
    code = cli.main(
        ["enterprise-10k", "--host", LOOPBACK, "--dry-run", "--environment-label", "lab"]
    )
    assert code == 0


def test_non_loopback_host_without_approval_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["pilot-1k", "--host", "https://example.invalid"]) == 2
    assert cli.LIVE_APPROVED_ENV in capsys.readouterr().err


def test_approval_without_environment_label_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(cli.LIVE_APPROVED_ENV, "1")
    _set_tokens(monkeypatch)
    assert cli.main(["pilot-1k", "--host", "https://example.invalid"]) == 2
    assert "--environment-label" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["0", "true", "yes", ""])
def test_only_the_literal_one_approves(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(cli.LIVE_APPROVED_ENV, value)
    code = cli.main(["pilot-1k", "--host", "https://example.invalid", "--environment-label", "x"])
    assert code == 2


def test_a_lookalike_loopback_host_is_refused() -> None:
    assert cli.main(["pilot-1k", "--host", "http://localhost.evil.example"]) == 2


def test_missing_tokens_exit_2_naming_variables_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["pilot-1k", "--host", LOOPBACK])
    assert code == 2
    err = capsys.readouterr().err
    assert all(name in err for name in cli.REQUIRED_ENV_NAMES)


def test_missing_websockets_package_fails_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _set_tokens(monkeypatch)
    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda _name: None)
    assert cli.main(["pilot-1k", "--host", LOOPBACK]) == 2
    err = capsys.readouterr().err
    assert "uv run --with websockets" in err and FAKE_SECRET not in err


def test_websocket_base_follows_the_scheme() -> None:
    assert cli.ws_base("http://127.0.0.1:8000/") == "ws://127.0.0.1:8000"
    assert cli.ws_base("https://example.invalid") == "wss://example.invalid"


def test_a_secret_cannot_be_passed_as_a_flag() -> None:
    parser = cli.build_parser()
    flags = {opt for action in parser._actions for opt in action.option_strings}
    assert not [f for f in flags if "secret" in f or "token" in f or "credential" in f]


def test_command_flags_split_into_argument_lists() -> None:
    args: Callable[[list[str]], Any] = cli.build_parser().parse_args
    ns = args(["pilot-1k", "--host", LOOPBACK, "--lag-cmd", "kubectl get hpa -o json"])
    assert ns.lag_cmd == ("kubectl", "get", "hpa", "-o", "json")


def test_windows_backslash_paths_survive_in_command_flags() -> None:
    path = "C:" + chr(92) + "tools" + chr(92) + "kubectl.exe"
    assert cli.split_command(f"{path} get hpa", posix=False) == (path, "get", "hpa")
    quoted = f'"{path}" get'
    assert cli.split_command(quoted, posix=False) == (path, "get")
    # posix mode treats a backslash as an escape: the reason non-POSIX is used on Windows
    assert cli.split_command(f"{path} get", posix=True) != (path, "get")


def test_json_list_command_is_taken_as_given() -> None:
    path = "C:" + chr(92) + "Program Files" + chr(92) + "tool.exe"
    assert cli.split_command(json.dumps([path, "get", "a b"])) == (path, "get", "a b")
    # not a list of strings: falls back to a plain split
    assert cli.split_command("[1, 2]", posix=True) == ("[1,", "2]")


def test_importing_the_runner_does_not_change_sys_path() -> None:
    import importlib.util
    import sys
    from pathlib import Path

    before = list(sys.path)
    spec = importlib.util.spec_from_file_location(
        "run_ingest_e2e_isolated_import", Path(cli.__file__)
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert sys.path == before


def test_capture_on_stages_use_the_content_bearing_locustfile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    calls: list[str] = []

    def fake_capture(*_a: Any, **_k: Any) -> tuple[int, None, str]:
        calls.append("capture")
        return 0, None, ""

    def fake_base(*_a: Any, **_k: Any) -> tuple[int, None, str]:
        calls.append("base")
        return 0, None, ""

    monkeypatch.setattr(cli, "run_capture_locust", fake_capture)
    monkeypatch.setattr(cli, "run_locust", fake_base)
    from profiles.definitions import resolve_run

    plan = resolve_run("pilot", host=LOOPBACK, duration_seconds=10, users=1)
    stage = cli.INGEST_PROFILES["capture-on"].stages(10, 1)[0]
    for flag in (True, False):
        cli.run_stages(
            [(stage, plan)],
            credentials_json="[]",
            evidence_dir=tmp_path,
            run_id="r",
            capture_content=flag,
        )
    assert calls == ["capture", "base"]
