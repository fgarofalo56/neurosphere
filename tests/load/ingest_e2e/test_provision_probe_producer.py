"""Offline tests of the probe producer provisioning CLI (a fake HTTP transport, no network)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from . import provision_probe_producer as cli

FAKE_ISSUED = "fake-probe-secret-for-test"
FAKE_ADMIN = "fake-admin-token-for-test"
LOOPBACK = "http://127.0.0.1:8000"


class FakeTransport:
    def __init__(self, status: int = 201, issued_for: str | None = None) -> None:
        self.status = status
        self.issued_for = issued_for
        self.calls: list[tuple[str, Mapping[str, str], Mapping[str, Any]]] = []

    def __call__(
        self, url: str, headers: Mapping[str, str], body: Mapping[str, Any]
    ) -> tuple[int, dict[str, Any] | None]:
        self.calls.append((url, headers, body))
        if self.status != 201:
            return self.status, {"detail": "nope"}
        return 201, {
            "schema_version": "1.0.0",
            "producer_id": self.issued_for or body["producer_id"],
            "secret": FAKE_ISSUED,
            "shown_once": True,
        }


def _args(tmp_path: Path, *extra: str, host: str = LOOPBACK) -> list[str]:
    return ["--host", host, "--env-file", str(tmp_path / "probe.env"), *extra]


def _run(
    tmp_path: Path,
    transport: FakeTransport,
    *extra: str,
    host: str = LOOPBACK,
    env: Mapping[str, str] | None = None,
) -> int:
    return cli.main(
        _args(tmp_path, *extra, host=host),
        env={cli.ENV_ADMIN_TOKEN: FAKE_ADMIN} if env is None else env,
        transport=transport,
        temp_dir=tmp_path,
    )


def test_success_writes_the_env_file_and_prints_only_id_and_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    transport = FakeTransport()
    assert _run(tmp_path, transport) == 0
    out = capsys.readouterr()
    assert FAKE_ISSUED not in out.out + out.err
    assert FAKE_ADMIN not in out.out + out.err
    assert "producer id: e2e-probe" in out.out
    assert str(tmp_path / "probe.env") in out.out
    lines = (tmp_path / "probe.env").read_text(encoding="utf-8").splitlines()
    assert lines == [
        "NS_E2E_PROBE_PRODUCER_ID=e2e-probe",
        f"NS_E2E_PROBE_PRODUCER_SECRET={FAKE_ISSUED}",
    ]
    assert len(transport.calls) == 1
    url, headers, _body = transport.calls[0]
    assert url == LOOPBACK + "/api/v1/admin/sources/producers"
    assert headers["Authorization"] == f"Bearer {FAKE_ADMIN}"


def test_request_body_has_the_admin_api_shape(tmp_path: Path) -> None:
    transport = FakeTransport()
    assert (
        _run(tmp_path, transport, "--probe-source", "probe-source", "--customer-id", "synthco") == 0
    )
    body = transport.calls[0][2]
    assert body == {
        "producer_id": "e2e-probe",
        "cloud": "commercial",
        "sources": {"probe-source": "application"},
        "customer_id": "synthco",
    }
    try:
        from neurosphere_api.admin.sources.producers.models import ProducerCreateRequest
    except ImportError:
        return  # the API package is not importable in this environment: the fields above stand
    ProducerCreateRequest.model_validate(body)


def test_non_loopback_host_is_refused_without_approval(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    transport = FakeTransport()
    code = _run(tmp_path, transport, host="https://example.invalid")
    assert code == 2
    assert transport.calls == []
    assert cli.LIVE_APPROVED_ENV in capsys.readouterr().err
    assert not (tmp_path / "probe.env").exists()


def test_non_loopback_host_with_approval_is_allowed(tmp_path: Path) -> None:
    transport = FakeTransport()
    env = {cli.ENV_ADMIN_TOKEN: FAKE_ADMIN, cli.LIVE_APPROVED_ENV: "1"}
    assert _run(tmp_path, transport, host="https://example.invalid", env=env) == 0


@pytest.mark.parametrize(
    "host",
    ["http://localhost.evil.example", "http://127.0.0.1.evil.example", "https://x/localhost"],
)
def test_loopback_lookalikes_are_refused(tmp_path: Path, host: str) -> None:
    transport = FakeTransport()
    assert _run(tmp_path, transport, host=host) == 2
    assert transport.calls == []


def test_env_file_outside_temp_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    allowed = tmp_path / "temp"
    allowed.mkdir()
    transport = FakeTransport()
    code = cli.main(
        ["--host", LOOPBACK, "--env-file", str(tmp_path / "elsewhere.env")],
        env={cli.ENV_ADMIN_TOKEN: FAKE_ADMIN},
        transport=transport,
        temp_dir=allowed,
    )
    assert code == 2
    assert transport.calls == []
    assert "temp/" in capsys.readouterr().err
    assert not (tmp_path / "elsewhere.env").exists()


def test_the_real_temp_dir_is_the_repo_temp_dir() -> None:
    assert cli.TEMP_DIR == cli.REPO_ROOT / "temp"
    assert cli.env_file_problem(cli.REPO_ROOT / "temp" / "x" / "probe.env") is None
    assert cli.env_file_problem(cli.REPO_ROOT / "docs" / "probe.env") is not None


def test_an_existing_env_file_is_not_overwritten(tmp_path: Path) -> None:
    (tmp_path / "probe.env").write_text("keep\n", encoding="utf-8")
    transport = FakeTransport()
    assert _run(tmp_path, transport) == 2
    assert (tmp_path / "probe.env").read_text(encoding="utf-8") == "keep\n"


def test_missing_admin_token_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    transport = FakeTransport()
    assert _run(tmp_path, transport, env={}) == 2
    assert cli.ENV_ADMIN_TOKEN in capsys.readouterr().err
    assert transport.calls == []


@pytest.mark.parametrize("status", [401, 403, 409, 500])
def test_api_errors_write_nothing_and_leak_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], status: int
) -> None:
    assert _run(tmp_path, FakeTransport(status=status)) == 1
    out = capsys.readouterr()
    assert FAKE_ADMIN not in out.out + out.err
    assert not (tmp_path / "probe.env").exists()


def test_a_response_for_another_producer_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path, FakeTransport(issued_for="someone-else")) == 1
    out = capsys.readouterr()
    assert FAKE_ISSUED not in out.out + out.err
    assert not (tmp_path / "probe.env").exists()


def test_a_transport_exception_is_reported_by_class_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_a: Any, **_k: Any) -> tuple[int, dict[str, Any] | None]:
        raise ConnectionError(f"connect failed with {FAKE_ADMIN}")

    code = cli.main(
        _args(tmp_path),
        env={cli.ENV_ADMIN_TOKEN: FAKE_ADMIN},
        transport=boom,
        temp_dir=tmp_path,
    )
    assert code == 1
    out = capsys.readouterr()
    assert "ConnectionError" in out.err
    assert FAKE_ADMIN not in out.out + out.err
