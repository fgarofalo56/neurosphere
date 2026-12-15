"""PRP-111 gateway capture live gate: refusals, no calls without approval, read-only by default.

Every test uses a fake `az` runner and a fake HTTP client; no subprocess and no network.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "gates" / "gateway_capture_live.py"
SUB = "11111111-2222-3333-4444-555555555555"
DOMAIN = "commercial:synthco:sandbox:domain:dom-001"
ARGS = [
    "--subscription",
    SUB,
    "--resource-group",
    "rg-test",
    "--apim-name",
    "apim-test",
    "--api-id",
    "llm",
    "--apim-api-version",
    "2099-01-01",
    "--gateway-url",
    "https://apim-test.azure-api.net",
    "--request-path",
    "/llm/deployments/gpt/chat/completions?api-version=2099-01-01",
    "--api-base-url",
    "https://api.example.test",
    "--domain-id",
    DOMAIN,
    "--budget-minutes",
    "1",
]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gateway_capture_live_under_test", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["gateway_capture_live_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


gate_mod = _load()

ENABLED = {
    "name": "azuremonitor",
    "properties": {
        "largeLanguageModel": {
            "logs": "enabled",
            "requests": {"messages": "all"},
            "responses": {"messages": "all"},
        }
    },
}
DISABLED = {"name": "azuremonitor", "properties": {"loggerId": "x"}}


class FakeAz:
    def __init__(self, diagnostics: list[dict[str, Any]], cloud: str = "AzureCloud") -> None:
        self.calls: list[list[str]] = []
        self.diagnostics = diagnostics
        self.cloud = cloud
        self.put_bodies: list[dict[str, Any]] = []

    def __call__(self, args: Sequence[str]) -> Any:
        a = list(args)
        self.calls.append(a)
        if a[:2] == ["cloud", "show"]:
            return gate_mod.AzResult(0, self.cloud, "")
        method = a[a.index("--method") + 1]
        url = a[a.index("--url") + 1]
        if method == "PUT":
            body = json.loads(Path(a[a.index("--body") + 1][1:]).read_text(encoding="utf-8"))
            self.put_bodies.append(body)
            return gate_mod.AzResult(0, json.dumps({"name": "azuremonitor", **body}), "")
        if url.split("?")[0].endswith("/diagnostics"):
            return gate_mod.AzResult(0, json.dumps({"value": self.diagnostics}), "")
        return gate_mod.AzResult(0, json.dumps(DISABLED), "")

    @property
    def writes(self) -> list[list[str]]:
        return [c for c in self.calls if "--method" in c and c[c.index("--method") + 1] != "GET"]


class FakeHttp:
    def __init__(self, items: list[dict[str, Any]] | None = None, echo_canary: bool = False):
        self.calls: list[tuple[str, str, Mapping[str, str], Any]] = []
        self.items = items
        self.echo_canary = echo_canary
        self.canary = ""

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: dict[str, Any] | None
    ) -> Any:
        self.calls.append((method, url, headers, body))
        if method == "POST":
            self.canary = body["messages"][0]["content"].rsplit(" ", 1)[-1] if body else ""
            return gate_mod.HttpResult(200, {}, "{}")
        items = self.items
        if items is None:
            future = (datetime.now(UTC) + timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
            items = [
                {
                    "interaction_id": "int-1",
                    "capture_source": "gateway_log",
                    "captured_at": future,
                    "redaction_state": "redacted",
                    "parts": [{"part": "prompt", "chars": 10}],
                }
            ]
        page = {"items": items, "continuation": None}
        if self.echo_canary:
            page["note"] = self.canary
        return gate_mod.HttpResult(200, {}, json.dumps(page))


@pytest.fixture
def approved(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_LIVE_APPROVED", "1")
    monkeypatch.setenv(gate_mod.APIM_KEY_ENV, "fake-apim-key-value")
    monkeypatch.setenv(gate_mod.API_AUTH_ENV, "fake-api-token-value")


def test_refuses_without_approval_before_parsing_and_calls_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NS_LIVE_APPROVED", raising=False)
    az, http = FakeAz([ENABLED]), FakeHttp()
    # Even an empty argument list is not parsed: the approval check comes first.
    assert gate_mod.main([], runner=az, http=http) == 2
    assert gate_mod.main(ARGS, runner=az, http=http) == 2
    assert az.calls == [] and http.calls == []


@pytest.mark.parametrize("value", ["0", "true", "yes", ""])
def test_only_the_value_1_approves(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("NS_LIVE_APPROVED", value)
    az, http = FakeAz([ENABLED]), FakeHttp()
    assert gate_mod.main(ARGS, runner=az, http=http) == 2
    assert az.calls == [] and http.calls == []


def _with(flag: str, value: str) -> list[str]:
    out = list(ARGS)
    out[out.index(flag) + 1] = value
    return out


@pytest.mark.parametrize(
    "argv",
    [
        _with("--subscription", "not-a-guid"),
        _with("--gateway-url", "http://apim-test.azure-api.net"),
        _with("--gateway-url", "https://apim-test.azure-api.us"),
        _with("--domain-id", "government:synthco:sandbox:domain:dom-001"),
        _with("--api-base-url", "http://api.example.test"),
        _with("--request-path", "https://elsewhere.test/x"),
        _with("--apim-api-version", "latest"),
        [*ARGS, "--enable-message-logging"],
    ],
)
@pytest.mark.usefixtures("approved")
def test_refuses_a_target_that_is_not_explicit_and_calls_nothing(argv: list[str]) -> None:
    az, http = FakeAz([ENABLED]), FakeHttp()
    assert gate_mod.main(argv, runner=az, http=http) == 2
    assert az.calls == [] and http.calls == []


@pytest.mark.usefixtures("approved")
def test_refuses_a_missing_required_target_argument() -> None:
    az, http = FakeAz([ENABLED]), FakeHttp()
    argv = [a for a in ARGS if a not in ("--apim-name", "apim-test")]
    with pytest.raises(SystemExit):
        gate_mod.main(argv, runner=az, http=http)
    assert az.calls == [] and http.calls == []


@pytest.mark.parametrize("missing", ["NS_GATEWAY_CAPTURE_APIM_KEY", "NS_GATEWAY_CAPTURE_API_TOKEN"])
@pytest.mark.usefixtures("approved")
def test_refuses_without_both_credentials_in_the_environment(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    monkeypatch.delenv(missing)
    az, http = FakeAz([ENABLED]), FakeHttp()
    assert gate_mod.main(ARGS, runner=az, http=http) == 2
    assert az.calls == [] and http.calls == []


@pytest.mark.usefixtures("approved")
def test_refuses_outside_the_commercial_cloud() -> None:
    az, http = FakeAz([ENABLED], cloud="AzureUSGovernment"), FakeHttp()
    assert gate_mod.main(ARGS, runner=az, http=http) == 2
    assert [c[:2] for c in az.calls] == [["cloud", "show"]]
    assert http.calls == []


@pytest.mark.usefixtures("approved")
def test_logging_off_prints_the_change_and_changes_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    az, http = FakeAz([DISABLED]), FakeHttp()
    assert gate_mod.main(ARGS, runner=az, http=http) == 2
    assert az.writes == []
    assert http.calls == []  # no model call when logging is off
    out = capsys.readouterr().out
    assert "largeLanguageModel" in out and "REFUSED" in out


@pytest.mark.usefixtures("approved")
def test_diagnostic_id_alone_does_not_enable_logging() -> None:
    az, http = FakeAz([DISABLED]), FakeHttp()
    assert gate_mod.main([*ARGS, "--diagnostic-id", "azuremonitor"], runner=az, http=http) == 2
    assert az.writes == [] and http.calls == []


@pytest.mark.usefixtures("approved")
def test_enable_flag_updates_only_the_named_existing_diagnostic() -> None:
    az, http = FakeAz([DISABLED]), FakeHttp()
    argv = [*ARGS, "--diagnostic-id", "azuremonitor", "--enable-message-logging"]
    assert gate_mod.main(argv, runner=az, http=http) == 0
    assert len(az.writes) == 1
    write = az.writes[0]
    assert write[write.index("--method") + 1] == "PUT"
    assert "/apis/llm/diagnostics/azuremonitor?" in write[write.index("--url") + 1]
    props = az.put_bodies[0]["properties"]
    assert props["loggerId"] == "x"  # the existing settings are kept
    assert gate_mod.llm_logging_enabled({"properties": props})


@pytest.mark.usefixtures("approved")
def test_pass_is_read_only_and_prints_no_content_or_credentials(
    capsys: pytest.CaptureFixture[str],
) -> None:
    az, http = FakeAz([ENABLED]), FakeHttp()
    assert gate_mod.main(ARGS, runner=az, http=http) == 0
    assert az.writes == []
    posts = [c for c in http.calls if c[0] == "POST"]
    assert len(posts) == 1
    assert posts[0][2] == {"Ocp-Apim-Subscription-Key": "fake-apim-key-value"}
    assert http.canary.startswith("NSCANARY-")
    out = capsys.readouterr().out
    assert "PASS" in out and '"gateway_log_interactions": 1' in out
    for leaked in (http.canary, "fake-apim-key-value", "fake-api-token-value", "Reply with"):
        assert leaked not in out


@pytest.mark.usefixtures("approved")
def test_fails_when_no_gateway_interaction_appears_in_the_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    az, http = FakeAz([ENABLED]), FakeHttp(items=[])
    clock = iter(range(0, 100_000, 30))
    original = gate_mod.Gate

    def fast_gate(**kw: Any) -> Any:
        return original(**kw, sleep=lambda _s: None, clock=lambda: float(next(clock)))

    monkeypatch.setattr(gate_mod, "Gate", fast_gate)
    assert gate_mod.main(ARGS, runner=az, http=http) == 1
    gets = [c for c in http.calls if c[0] == "GET"]
    assert len(gets) >= 2  # polled more than once before giving up


@pytest.mark.usefixtures("approved")
def test_fails_when_the_canary_shows_up_in_metadata() -> None:
    az, http = FakeAz([ENABLED]), FakeHttp(echo_canary=True)
    assert gate_mod.main(ARGS, runner=az, http=http) == 1


def test_logging_check_needs_both_sides_logged() -> None:
    llm = dict(ENABLED["properties"]["largeLanguageModel"])
    assert gate_mod.llm_logging_enabled(ENABLED)
    assert not gate_mod.llm_logging_enabled(
        {"properties": {"largeLanguageModel": {**llm, "responses": {"messages": "none"}}}}
    )
    assert not gate_mod.llm_logging_enabled(
        {"properties": {"largeLanguageModel": {**llm, "logs": "disabled"}}}
    )
    assert not gate_mod.llm_logging_enabled(DISABLED)
