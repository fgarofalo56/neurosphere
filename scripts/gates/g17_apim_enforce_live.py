"""G17 live run: governance ENFORCEMENT on an APIM gateway (PRP-112 item 7), Commercial only.

Operator-approved only. Refuses unless NS_LIVE_APPROVED=1 (checked first, before argument parsing
and before any network call). It creates NO Azure resource and runs no `az` command: it drives the
PRODUCT path of a running NeuroSphere API against a THROWAWAY API Management gateway that the G17
manage run (`g17_apim_manage_live.py`) already registered in manage mode, in the Limitlessdata
subscription, with at least one grant published on it. The reused Loom APIM is never a target:
the operator names the gateway id twice (`--gateway-id` and `--confirm-throwaway`) and a gateway
whose registered name contains "loom" is refused.

Steps (each needs explicit operator approval), in order:
  inventory    GET the binding; it must be a gateway binding in enforce mode (PRP-108 approved).
  apply        POST .../apply (canary); the operator validates, confirms and approves the intent
               in the UI; the script waits for a terminal state, then POST .../record.
  probe        two model calls through the gateway with the operator's subscription key: an
               allowed deployment must not be refused 403, a disallowed one must be refused 403
               with code ns_deployment_not_allowed.
  check        POST .../check: the gateway must still match (drifted false).
  remove       the operator returns the binding to audit (approved enforcement_mode_change) when
               asked; POST .../remove, wait, POST .../record (state pending).

An unapproved step prints what it would do, is recorded `skipped_awaiting_operator`, and every
later step is skipped. Tokens and keys are read from the environment variables named by
--api-token-env and --gateway-key-env, kept in memory, never printed or written.

Evidence: docs/evidence/G17/enforce-<UTC stamp>.{json,md}, written only after a run that reached
at least one live step. No evidence file means the step did not run: G17 enforcement stays OPEN
(handed to PRP-136).

Exit codes: 0 PASS, 1 FAIL, 2 REFUSED (nothing changed) or OPEN (a step awaited the operator).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote, urlparse

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # pyright: ignore[reportAttributeAccessIssue]

REPO = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = REPO / "docs" / "evidence" / "G17"
GATE = "G17"
SCRIPT_VERSION = "1.0.0"
RESULT_OPEN = "OPEN"
BASE = "/api/v1/governance/enforcement/gateway"
ACTIONS = "/api/v1/actions"
STEPS: tuple[str, ...] = ("inventory", "apply", "probe", "check", "remove")
TERMINAL_OK = "succeeded"
TERMINAL_BAD = ("failed", "rolled_back", "expired", "rejected", "cancelled")
DENY_CODE = "ns_deployment_not_allowed"
_GATEWAY_ID = re.compile(r"^gw-[0-9a-f]{32}$")
_BINDING_ID = re.compile(r"^b-[0-9a-f]{32}$")
_DEPLOYMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

REFUSAL = (
    "REFUSED: G17 enforcement drives a real gateway change through the NeuroSphere action "
    "executor; set NS_LIVE_APPROVED=1. No network call was made."
)


class Api(Protocol):
    def request(self, method: str, path: str, body: Any | None = None) -> tuple[int, Any]: ...


class Probe(Protocol):
    def call(self, deployment: str) -> tuple[int, Any]: ...


@dataclass
class HttpApi:  # pragma: no cover - live only
    base_url: str
    token: str

    def request(self, method: str, path: str, body: Any | None = None) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(  # noqa: S310 - https enforced in main
            self.base_url.rstrip("/") + path,
            data=data,
            method=method,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
                return resp.status, json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            return exc.code, json.loads(raw) if raw else None


@dataclass
class HttpProbe:  # pragma: no cover - live only
    """One chat completion through the gateway, Azure OpenAI route shape."""

    gateway_url: str
    api_path: str
    key: str

    def call(self, deployment: str) -> tuple[int, Any]:
        path = f"/{self.api_path.strip('/')}/deployments/{quote(deployment)}/chat/completions"
        req = urllib.request.Request(  # noqa: S310 - https enforced in main
            self.gateway_url.rstrip("/") + path + "?api-version=2024-10-21",
            data=json.dumps({"messages": [{"role": "user", "content": "ping"}]}).encode("utf-8"),
            method="POST",
            headers={"Ocp-Apim-Subscription-Key": self.key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
                return resp.status, None
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw) if raw else None
            except ValueError:
                return exc.code, None


@dataclass
class EnforceGate:
    api: Api
    probe: Probe | None
    domain: str
    binding_id: str
    gateway_id: str
    allowed_deployment: str
    denied_deployment: str
    approve_steps: set[str]
    approve_all: bool
    run_id: str
    wait_seconds: int = 1800
    poll_seconds: float = 15.0
    sleep: Callable[[float], None] = time.sleep
    prompt: Callable[[str], None] = print
    steps: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    ran_live: bool = False

    def _path(self, suffix: str = "") -> str:
        return f"{BASE}/domains/{quote(self.domain, safe=':')}/bindings/{self.binding_id}{suffix}"

    def _record(self, step: str, result: str, **detail: Any) -> None:
        self.steps.append({"step": step, "result": result, **detail})

    def _key(self, step: str) -> str:
        return f"g17-enforce-{step}-{self.run_id}"[:128]

    def _wait(self, intent_id: str) -> str:
        path = f"{ACTIONS}/domains/{quote(self.domain, safe=':')}/intents/{intent_id}"
        waited = 0.0
        while waited <= self.wait_seconds:
            status, body = self.api.request("GET", path)
            state = (body or {}).get("intent", {}).get("state") if status == 200 else None
            if state == TERMINAL_OK or state in TERMINAL_BAD:
                return str(state)
            self.sleep(self.poll_seconds)
            waited += self.poll_seconds
        return "timeout"

    def _draft_and_record(self, step: str, verb: str, body: dict[str, Any]) -> bool:
        status, view = self.api.request("POST", self._path(f"/{verb}"), body)
        self.ran_live = True
        if status not in (200, 201):
            self._record(step, "fail", status=status, reason=(view or {}).get("reason"))
            return False
        intent_id = view["intent"]["intent_id"]
        self.prompt(
            f"[{step}] intent {intent_id} drafted: validate, confirm and approve it in the UI."
        )
        state = self._wait(intent_id)
        if state != TERMINAL_OK:
            self._record(step, "fail", intent_id=intent_id, state=state)
            return False
        status, recorded = self.api.request("POST", self._path("/record"), {"intent_id": intent_id})
        binding = (recorded or {}).get("binding", {})
        ok = status == 200 and binding.get("state") == ("applied" if verb == "apply" else "pending")
        self._record(
            step,
            "pass" if ok else "fail",
            intent_id=intent_id,
            state=binding.get("state"),
            last_verified_at=binding.get("last_verified_at"),
        )
        return ok

    def inventory(self) -> bool:
        status, view = self.api.request("GET", self._path())
        self.ran_live = True
        binding = (view or {}).get("binding", {})
        ok = (
            status == 200
            and binding.get("point") == "gateway"
            and binding.get("mode") == "enforce"
            and binding.get("cloud") == "commercial"
            and not (view or {}).get("advisory")
        )
        gateways = [g.get("gateway_id") for g in (view or {}).get("gateways", [])]
        target = (binding.get("target") or {}).get("canonical_id", "")
        on_gateway = self.gateway_id in gateways or target.endswith(self.gateway_id)
        names = [g.get("name", "") for g in (view or {}).get("gateways", [])]
        if any("loom" in str(n).lower() for n in names if n):
            self._record("inventory", "fail", reason="loom_gateway_refused")
            return False
        self._record(
            "inventory",
            "pass" if ok and on_gateway else "fail",
            mode=binding.get("mode"),
            state=binding.get("state"),
        )
        return ok and on_gateway

    def apply(self) -> bool:
        body = {
            "rollout": "canary",
            "gateway_id": self.gateway_id,
            "idempotency_key": self._key("apply"),
        }
        return self._draft_and_record("apply", "apply", body)

    def run_probe(self) -> bool:
        if self.probe is None:
            self._record("probe", "fail", reason="no_probe")
            return False
        self.ran_live = True
        allowed, _ = self.probe.call(self.allowed_deployment)
        denied, body = self.probe.call(self.denied_deployment)
        code = ((body or {}).get("error") or {}).get("code") if isinstance(body, dict) else None
        ok = allowed != 403 and denied == 403 and code == DENY_CODE
        self._record("probe", "pass" if ok else "fail", allowed_status=allowed, denied=denied)
        return ok

    def check(self) -> bool:
        status, view = self.api.request("POST", self._path("/check"), {})
        self.ran_live = True
        ok = status == 200 and (view or {}).get("drifted") is False
        self._record("check", "pass" if ok else "fail", status=status)
        return ok

    def remove(self) -> bool:
        self.prompt(
            "[remove] return the binding to audit first (approved enforcement_mode_change)."
        )
        body = {"gateway_id": self.gateway_id, "idempotency_key": self._key("remove")}
        return self._draft_and_record("remove", "remove", body)


def approved(step: str, steps: set[str], all_steps: bool) -> bool:
    return all_steps or step in steps


def run_gate(gate: EnforceGate) -> tuple[int, dict[str, Any]]:
    actions: dict[str, Callable[[], bool]] = {
        "inventory": gate.inventory,
        "apply": gate.apply,
        "probe": gate.run_probe,
        "check": gate.check,
        "remove": gate.remove,
    }
    result = "PASS"
    for step in STEPS:
        if result != "PASS":
            gate._record(step, "skipped")  # pyright: ignore[reportPrivateUsage]
            continue
        if not approved(step, gate.approve_steps, gate.approve_all):
            gate.prompt(f"[{step}] awaiting operator approval: pass --approve-step {step}")
            gate._record(step, "skipped_awaiting_operator")  # pyright: ignore[reportPrivateUsage]
            result = RESULT_OPEN
            continue
        if not actions[step]():
            result = "FAIL"
    code = {"PASS": 0, "FAIL": 1, RESULT_OPEN: 2}[result]
    return code, build_evidence(gate, result)


def build_evidence(gate: EnforceGate, result: str) -> dict[str, Any]:
    return {
        "gate": GATE,
        "step": "enforcement",
        "script_version": SCRIPT_VERSION,
        "result": result,
        "ran_live_steps": gate.ran_live,
        "run_id": gate.run_id,
        "domain": gate.domain,
        "binding_id": gate.binding_id,
        "gateway_id": gate.gateway_id,
        "steps": gate.steps,
    }


def render_markdown(ev: Mapping[str, Any]) -> str:
    lines = [
        f"# {GATE} enforcement run {ev['run_id']}",
        "",
        f"Result: {ev['result']}. Binding `{ev['binding_id']}` on gateway `{ev['gateway_id']}`.",
        "",
        "| Step | Result |",
        "|---|---|",
    ]
    lines += [f"| {s['step']} | {s['result']} |" for s in ev["steps"]]
    return "\n".join(lines) + "\n"


def write_evidence(ev: Mapping[str, Any], out_dir: Path, secrets: list[str]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    text = json.dumps(ev, indent=2, sort_keys=True)
    md = render_markdown(ev)
    for secret in (s for s in secrets if s):
        text, md = text.replace(secret, "<redacted>"), md.replace(secret, "<redacted>")
    (out_dir / f"enforce-{stamp}.json").write_text(text + "\n", encoding="utf-8")
    path = out_dir / f"enforce-{stamp}.md"
    path.write_text(md, encoding="utf-8")
    return path


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="G17 live run: governance enforcement on APIM.")
    p.add_argument("--api-url", required=True)
    p.add_argument("--api-token-env", default="NS_G17_API_TOKEN")
    p.add_argument("--domain", required=True)
    p.add_argument("--binding-id", required=True)
    p.add_argument("--gateway-id", required=True)
    p.add_argument("--confirm-throwaway", required=True, help="repeat --gateway-id")
    p.add_argument("--gateway-url", default="")
    p.add_argument("--gateway-api-path", default="openai")
    p.add_argument("--gateway-key-env", default="NS_G17_GATEWAY_KEY")
    p.add_argument("--allowed-deployment", required=True)
    p.add_argument("--denied-deployment", required=True)
    p.add_argument("--approve-step", action="append", default=[], choices=STEPS)
    p.add_argument("--approve-all-steps", action="store_true")
    p.add_argument("--wait-seconds", type=int, default=1800)
    p.add_argument("--evidence-dir", default=str(EVIDENCE_DIR))
    return p


def _refuse(message: str) -> int:
    print(f"REFUSED: {message} Nothing changed.", file=sys.stderr)
    return 2


def main(
    argv: list[str] | None = None, *, api: Api | None = None, probe: Probe | None = None
) -> int:
    if os.environ.get("NS_LIVE_APPROVED") != "1":
        print(REFUSAL, file=sys.stderr)
        return 2
    args = build_parser().parse_args(argv)
    if not _GATEWAY_ID.fullmatch(args.gateway_id) or args.confirm_throwaway != args.gateway_id:
        return _refuse("--confirm-throwaway must repeat a valid --gateway-id.")
    if not _BINDING_ID.fullmatch(args.binding_id):
        return _refuse("--binding-id is not a binding id.")
    if not args.domain.startswith("commercial:"):
        return _refuse("G17 enforcement is Commercial only; Government stays OPEN.")
    for name in (args.allowed_deployment, args.denied_deployment):
        if not _DEPLOYMENT.fullmatch(name):
            return _refuse("a deployment name is not valid.")
    if args.allowed_deployment == args.denied_deployment:
        return _refuse("the allowed and denied deployments must differ.")
    for label, url in (("--api-url", args.api_url), ("--gateway-url", args.gateway_url)):
        if url and urlparse(url).scheme != "https":
            return _refuse(f"{label} must be an https URL.")
    secrets: list[str] = []
    if api is None:  # pragma: no cover - live only
        token = os.environ.get(args.api_token_env, "")
        if not token:
            return _refuse("the API token environment variable is empty.")
        secrets.append(token)
        api = HttpApi(args.api_url, token)
    if probe is None and args.gateway_url:  # pragma: no cover - live only
        key = os.environ.get(args.gateway_key_env, "")
        if not key:
            return _refuse("the gateway key environment variable is empty.")
        secrets.append(key)
        probe = HttpProbe(args.gateway_url, args.gateway_api_path, key)
    gate = EnforceGate(
        api=api,
        probe=probe,
        domain=args.domain,
        binding_id=args.binding_id,
        gateway_id=args.gateway_id,
        allowed_deployment=args.allowed_deployment,
        denied_deployment=args.denied_deployment,
        approve_steps=set(args.approve_step),
        approve_all=args.approve_all_steps,
        run_id=datetime.now(UTC).strftime("%Y%m%d%H%M%S"),
        wait_seconds=args.wait_seconds,
    )
    code, evidence = run_gate(gate)
    if evidence["ran_live_steps"]:
        path = write_evidence(evidence, Path(args.evidence_dir), secrets)
        print(f"{evidence['result']}: wrote {path}")
    else:
        print(f"{evidence['result']}: no live step ran; no evidence written (G17 enforce OPEN)")
    return code


if __name__ == "__main__":
    sys.exit(main())
