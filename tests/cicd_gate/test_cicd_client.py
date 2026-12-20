"""PRP-129 criterion 8: the Action's stdlib client against a local fake server.

Exit codes 0/1/2 follow the API answer; a network error, a redirect, 401, 403, 404, 429, 5xx and
an oversized or malformed answer all exit 2, never 0. The token is never printed or written to an
output. ``fail-on-unknown: false`` turns only an API answer of exit 2 into 0.
"""

from __future__ import annotations

import importlib.util
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from .fake_ns_server import (
    ACCESS_TOKEN,
    FAKE_CHECK_ID,
    OIDC_TOKEN,
    REQUEST_TOKEN,
    Behaviour,
    answer,
    fake_server,
)

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "integrations" / "github-action" / "check.py"
VERSION = "commercial:contoso:foundry:agent_version:triage-bot/v2"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("ns_cicd_check", CHECK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(module)
    return module


def _env(base: str, tmp_path: Path, **inputs: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NS_INPUT_", "ACTIONS_ID"))}
    env.update(
        {
            "ACTIONS_ID_TOKEN_REQUEST_URL": base + "/oidc?api-version=2.0",
            "ACTIONS_ID_TOKEN_REQUEST_TOKEN": REQUEST_TOKEN,
            "GITHUB_OUTPUT": str(tmp_path / "out.txt"),
            "GITHUB_REPOSITORY": "contoso/triage-bot",
            "GITHUB_RUN_ID": "42",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_WORKSPACE": str(tmp_path),
            "NS_INPUT_API_URL": base,
            "NS_INPUT_API_SCOPE": "api://neurosphere-test/.default",
            "NS_INPUT_TENANT_ID": "contoso.example",
            "NS_INPUT_CLIENT_ID": "ci-app",
            "NS_INPUT_AUTHORITY_HOST": base,
            "NS_INPUT_AGENT_VERSION_ID": VERSION,
            "NS_INPUT_TIMEOUT_SECONDS": "5",
        }
    )
    env.update({"NS_INPUT_" + k.upper(): v for k, v in inputs.items()})
    return env


def _run(env: dict[str, str]) -> tuple[int, str, dict[str, str]]:
    done = subprocess.run(
        [sys.executable, str(CHECK)], env=env, capture_output=True, text=True, timeout=60
    )
    outputs: dict[str, str] = {}
    out_file = Path(env["GITHUB_OUTPUT"])
    if out_file.exists():
        for line in out_file.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            outputs[key] = value
    text = done.stdout + done.stderr + out_file.read_text(encoding="utf-8")
    return done.returncode, text, outputs


def _no_secret(text: str) -> None:
    for secret in (ACCESS_TOKEN, OIDC_TOKEN, REQUEST_TOKEN):
        assert secret not in text


@pytest.mark.parametrize(
    ("body", "expected", "result"),
    [
        (answer("pass", 0), 0, "pass"),
        (answer("fail", 1), 1, "fail"),
        (answer("warn", 0), 0, "warn"),
        (answer("warn", 2), 2, "warn"),
    ],
)
def test_answer_exit_codes(
    tmp_path: Path, body: dict[str, Any], expected: int, result: str
) -> None:
    with fake_server(Behaviour(api_body=body)) as (base, seen):
        code, text, outputs = _run(_env(base, tmp_path))
    assert code == expected
    assert outputs["result"] == result and outputs["exit-code"] == str(body["exit_code"])
    assert outputs["check-id"] == FAKE_CHECK_ID
    assert "registered=" in outputs["reasons"]
    _no_secret(text)
    assert seen.api[0]["auth"] == "Bearer " + ACCESS_TOKEN
    assert seen.api[0]["body"]["pipeline"] == {
        "provider": "github_actions",
        "run_ref": "contoso/triage-bot/runs/42/1",
    }


def test_federation_flow_uses_the_documented_fields(tmp_path: Path) -> None:
    with fake_server(Behaviour()) as (base, seen):
        code, _, _ = _run(_env(base, tmp_path))
    assert code == 0
    oidc = seen.oidc[0]
    assert oidc["auth"] == "Bearer " + REQUEST_TOKEN
    assert oidc["query"]["audience"] == ["api://AzureADTokenExchange"]
    assert oidc["accept"] == "application/json; api-version=2.0"
    token = seen.token[0]
    assert token["grant_type"] == ["client_credentials"]
    assert token["client_assertion_type"] == [
        "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
    ]
    assert token["client_assertion"] == [OIDC_TOKEN]
    assert token["scope"] == ["api://neurosphere-test/.default"]
    assert token["client_id"] == ["ci-app"]
    assert "client_secret" not in token


def test_government_uses_the_gov_audience(tmp_path: Path) -> None:
    with fake_server(Behaviour()) as (base, seen):
        code, _, _ = _run(_env(base, tmp_path, cloud="government"))
    assert code == 0
    assert seen.oidc[0]["query"]["audience"] == ["api://AzureADTokenExchangeUSGov"]


def test_default_authorities_per_cloud() -> None:
    module = _load()
    assert module.AUTHORITIES["commercial"] == "https://login.microsoftonline.com"
    assert module.AUTHORITIES["government"] == "https://login.microsoftonline.us"


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500, 502, 503])
def test_http_errors_exit_two(tmp_path: Path, status: int) -> None:
    behaviour = Behaviour(
        api_status=status, api_body={"code": "x"}, api_headers={"Retry-After": "5"}
    )
    with fake_server(behaviour) as (base, _):
        code, text, outputs = _run(_env(base, tmp_path, fail_on_unknown="false"))
    assert code == 2  # never 0, even with fail-on-unknown false
    assert outputs["result"] == "error" and outputs["reasons"] == f"http_{status}"
    _no_secret(text)


def test_a_redirect_is_not_followed(tmp_path: Path) -> None:
    behaviour = Behaviour(
        api_status=302, api_body={}, api_headers={"Location": "https://elsewhere.invalid/x"}
    )
    with fake_server(behaviour) as (base, seen):
        code, _, outputs = _run(_env(base, tmp_path))
    assert code == 2 and outputs["reasons"] == "http_302"
    assert len(seen.api) == 1


def test_fail_on_unknown_false_only_relaxes_an_answered_two(tmp_path: Path) -> None:
    with fake_server(Behaviour(api_body=answer("warn", 2))) as (base, _):
        code, text, _ = _run(_env(base, tmp_path, fail_on_unknown="false"))
    assert code == 0
    assert "could not decide" in text


@pytest.mark.parametrize(
    "raw",
    [
        b"{not json",
        b"[]",
        b'{"result": "pass", "exit_code": 1, "checks": [], "check_id": "x"}',
        b'{"result": "maybe", "exit_code": 0, "checks": [], "check_id": "x"}',
        b'{"result": "pass", "exit_code": 0, "checks": "no", "check_id": "x"}',
        b'{"result": "pass", "exit_code": 0, "checks": []}',
    ],
)
def test_malformed_answers_exit_two(tmp_path: Path, raw: bytes) -> None:
    with fake_server(Behaviour(api_raw=raw)) as (base, _):
        code, _, outputs = _run(_env(base, tmp_path))
    assert code == 2 and outputs["result"] == "error"


def test_oversize_answer_exits_two(tmp_path: Path) -> None:
    raw = b'{"pad": "' + b"x" * 70000 + b'"}'
    with fake_server(Behaviour(api_raw=raw)) as (base, _):
        code, _, outputs = _run(_env(base, tmp_path))
    assert code == 2 and outputs["reasons"] == "answer_too_large"


def test_unreachable_api_exits_two(tmp_path: Path) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with fake_server(Behaviour()) as (base, _):
        env = _env(base, tmp_path)
        env["NS_INPUT_API_URL"] = f"http://127.0.0.1:{port}"
        code, text, outputs = _run(env)
    assert code == 2 and outputs["reasons"] == "network_error"
    _no_secret(text)


def test_missing_id_token_permission_exits_two(tmp_path: Path) -> None:
    with fake_server(Behaviour()) as (base, _):
        env = _env(base, tmp_path)
        del env["ACTIONS_ID_TOKEN_REQUEST_URL"]
        code, text, outputs = _run(env)
    assert code == 2 and outputs["reasons"] == "oidc_unavailable"
    assert "id-token: write" in text


def test_token_exchange_failure_exits_two(tmp_path: Path) -> None:
    behaviour = Behaviour(token_failures=[(400, "AADSTS700213: no matching subject")])
    with fake_server(behaviour) as (base, seen):
        code, _, outputs = _run(_env(base, tmp_path))
    assert code == 2 and outputs["reasons"] == "token_http_400"
    assert seen.api == []


def test_propagation_error_is_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load()
    behaviour = Behaviour(token_failures=[(400, "AADSTS70021: No matching federated identity")])
    with fake_server(behaviour) as (base, seen):
        for key, value in _env(base, tmp_path).items():
            monkeypatch.setenv(key, value)
        config = module.load_config()
        assert module.exchange(config, OIDC_TOKEN, wait=0.0) == ACCESS_TOKEN
    assert len(seen.token) == 2


def test_plain_http_to_a_remote_host_is_refused(tmp_path: Path) -> None:
    with fake_server(Behaviour()) as (base, seen):
        env = _env(base, tmp_path)
        env["NS_INPUT_API_URL"] = "http://ns.example.com"
        code, _, outputs = _run(env)
    assert code == 2 and outputs["reasons"] == "invalid_api_url"
    assert seen.oidc == []


def test_config_file_is_hashed(tmp_path: Path) -> None:
    config = tmp_path / "agent.yaml"
    config.write_bytes(b"model: small\n")
    import hashlib

    expected = "sha256:" + hashlib.sha256(b"model: small\n").hexdigest()
    with fake_server(Behaviour()) as (base, seen):
        code, _, _ = _run(_env(base, tmp_path, config_file=str(config)))
    assert code == 0
    assert seen.api[0]["body"]["config_hash"] == expected


def test_config_file_outside_the_workspace_is_refused(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (tmp_path / "secret.txt").write_bytes(b"x")
    with fake_server(Behaviour()) as (base, seen):
        env = _env(base, tmp_path, config_file="../secret.txt")
        env["GITHUB_WORKSPACE"] = str(workspace)
        code, _, outputs = _run(env)
    assert code == 2 and outputs["reasons"] == "config_file_outside_workspace"
    assert seen.oidc == []


def test_missing_subject_exits_two(tmp_path: Path) -> None:
    with fake_server(Behaviour()) as (base, seen):
        code, _, outputs = _run(_env(base, tmp_path, agent_version_id=""))
    assert code == 2 and outputs["reasons"] == "missing_input"
    assert seen.oidc == []


def test_an_unexpected_check_id_is_not_written_to_outputs(tmp_path: Path) -> None:
    injected = answer("pass", 0)
    injected["check_id"] = "chk-x" + chr(10) + "result=pass"
    with fake_server(Behaviour(api_body=injected)) as (base, _):
        code, _, outputs = _run(_env(base, tmp_path))
    assert code == 0
    assert outputs["check-id"] == ""
    assert outputs["result"] == "pass"


def test_an_unexpected_exception_exits_two_without_its_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load()

    def boom() -> Any:
        raise ValueError("message-that-must-not-print")

    monkeypatch.setattr(module, "load_config", boom)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out.txt"))
    assert module.run() == 2
    printed = capsys.readouterr()
    assert "message-that-must-not-print" not in printed.out + printed.err
    assert "client_error ValueError" in printed.out
    written = (tmp_path / "out.txt").read_text(encoding="utf-8")
    assert "exit-code=2" in written and "reasons=client_error" in written
