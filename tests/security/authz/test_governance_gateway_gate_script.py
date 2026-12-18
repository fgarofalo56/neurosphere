"""G17 enforcement gate script (PRP-112 item 7): refusal paths and step order, with fakes only.

No network: ``NS_LIVE_APPROVED=1`` is only ever set together with a fake API and a fake probe.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "gates" / "g17_apim_enforce_live.py"
GW = "gw-" + "e" * 32
BINDING = "b-" + "1" * 32
DOMAIN = "commercial:c1:neurosphere:domain:finance"
ARGS = [
    "--api-url",
    "https://ns.example.net",
    "--domain",
    DOMAIN,
    "--binding-id",
    BINDING,
    "--gateway-id",
    GW,
    "--confirm-throwaway",
    GW,
    "--allowed-deployment",
    "chat-prod",
    "--denied-deployment",
    "other-prod",
]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("g17_enforce_under_test", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["g17_enforce_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


g17 = _load()


class FakeApi:
    def __init__(self, *, mode: str = "enforce", name: str = "apim-g17") -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.mode = mode
        self.name = name
        self._next = 0

    def request(self, method: str, path: str, body: Any | None = None) -> tuple[int, Any]:
        self.calls.append((method, path, body))
        if method == "GET" and path.endswith(BINDING):
            return 200, {
                "binding": {"point": "gateway", "mode": self.mode, "cloud": "commercial"},
                "gateways": [{"gateway_id": GW, "name": self.name}],
                "advisory": None,
            }
        if path.endswith(("/apply", "/remove")):
            self._next += 1
            return 201, {"intent": {"intent_id": f"i-{self._next}"}}
        if "/intents/" in path:
            return 200, {"intent": {"state": "succeeded"}}
        if path.endswith("/record"):
            state = "applied" if self._next == 1 else "pending"
            return 200, {"binding": {"state": state, "last_verified_at": "2027-01-01T00:00:00Z"}}
        if path.endswith("/check"):
            return 200, {"drifted": False}
        return 404, None


class FakeProbe:
    def call(self, deployment: str) -> tuple[int, Any]:
        if deployment == "chat-prod":
            return 200, None
        return 403, {"error": {"code": "ns_deployment_not_allowed"}}


def test_refuses_without_live_approval_before_parsing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("NS_LIVE_APPROVED", raising=False)
    api = FakeApi()
    assert g17.main([], api=api) == 2  # no arguments at all: still the approval refusal
    assert "NS_LIVE_APPROVED=1" in capsys.readouterr().err
    assert api.calls == []


@pytest.mark.parametrize(
    ("swap", "value"),
    [
        ("--confirm-throwaway", "gw-" + "f" * 32),
        ("--gateway-id", "apim-loom"),
        ("--binding-id", "not-a-binding"),
        ("--domain", "government:c1:neurosphere:domain:finance"),
        ("--denied-deployment", "chat-prod"),
        ("--api-url", "http://ns.example.net"),
        ("--allowed-deployment", 'x" || true'),
    ],
)
def test_bad_inputs_are_refused_with_nothing_called(
    monkeypatch: pytest.MonkeyPatch, swap: str, value: str
) -> None:
    monkeypatch.setenv("NS_LIVE_APPROVED", "1")
    argv = list(ARGS)
    argv[argv.index(swap) + 1] = value
    api = FakeApi()
    assert g17.main(argv, api=api, probe=FakeProbe()) == 2
    assert api.calls == []


def test_unapproved_step_is_open_and_writes_no_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("NS_LIVE_APPROVED", "1")
    api = FakeApi()
    code = g17.main([*ARGS, "--evidence-dir", str(tmp_path)], api=api, probe=FakeProbe())
    assert code == 2
    assert api.calls == []
    assert list(tmp_path.iterdir()) == []


def test_all_steps_pass_in_order_with_fakes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("NS_LIVE_APPROVED", "1")
    api = FakeApi()
    gate = g17.EnforceGate(
        api=api,
        probe=FakeProbe(),
        domain=DOMAIN,
        binding_id=BINDING,
        gateway_id=GW,
        allowed_deployment="chat-prod",
        denied_deployment="other-prod",
        approve_steps=set(),
        approve_all=True,
        run_id="test",
        sleep=lambda _s: None,
        prompt=lambda _m: None,
    )
    code, evidence = g17.run_gate(gate)
    assert code == 0, evidence
    assert [s["step"] for s in evidence["steps"]] == list(g17.STEPS)
    assert all(s["result"] == "pass" for s in evidence["steps"])
    posted = [p for m, p, _ in api.calls if m == "POST"]
    assert [p.rsplit("/", 1)[-1] for p in posted] == [
        "apply",
        "record",
        "check",
        "remove",
        "record",
    ]
    path = g17.write_evidence(evidence, tmp_path, ["secret-value"])
    assert path.name.startswith("enforce-") and "secret-value" not in path.read_text("utf-8")


def test_a_binding_not_in_enforce_fails_and_skips_the_rest() -> None:
    gate = g17.EnforceGate(
        api=FakeApi(mode="audit"),
        probe=FakeProbe(),
        domain=DOMAIN,
        binding_id=BINDING,
        gateway_id=GW,
        allowed_deployment="chat-prod",
        denied_deployment="other-prod",
        approve_steps=set(),
        approve_all=True,
        run_id="test",
        sleep=lambda _s: None,
        prompt=lambda _m: None,
    )
    code, evidence = g17.run_gate(gate)
    assert code == 1
    assert [s["result"] for s in evidence["steps"]] == ["fail"] + ["skipped"] * 4


def test_a_loom_gateway_is_refused() -> None:
    gate = g17.EnforceGate(
        api=FakeApi(name="loom-apim"),
        probe=FakeProbe(),
        domain=DOMAIN,
        binding_id=BINDING,
        gateway_id=GW,
        allowed_deployment="chat-prod",
        denied_deployment="other-prod",
        approve_steps={"inventory"},
        approve_all=False,
        run_id="test",
        prompt=lambda _m: None,
    )
    code, evidence = g17.run_gate(gate)
    assert code == 1
    assert evidence["steps"][0]["reason"] == "loom_gateway_refused"
