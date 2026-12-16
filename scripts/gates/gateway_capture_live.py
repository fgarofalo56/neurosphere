"""PRP-111 live gate: gateway message capture through APIM, Azure Commercial only.

Operator-approved only. Refuses unless NS_LIVE_APPROVED=1 (checked first, before argument
parsing, any `az` invocation or any HTTP request). It never creates or deletes a resource: the
target API Management service, its API, the NeuroSphere deployment, the gateway registration, the
capture policy and the gateway poller (with NS_GATEWAY_POLL_CAPTURE_ENABLED=true) must already
exist, all named explicitly by the operator.

Phases, each with a pass/fail status in the printed evidence:

1. logging: read the API's diagnostics (ARM GET, read only) and check that one of them logs LLM
   messages (`largeLanguageModel` with logs enabled and `messages: all` for requests and
   responses). When none does, the exact ARM change is printed and the run stops, unchanged.
   Only with BOTH --diagnostic-id (an existing diagnostic) and --enable-message-logging is that
   change applied, as an update of that one diagnostic; nothing is ever created.
2. send: one synthetic chat request through the gateway. Its prompt carries a canary
   (`NSCANARY-<uuid>`) generated at run time. One paid model call, a few output tokens.
3. capture: poll the API's metadata route `GET /api/v1/domains/{domain}/interactions` until an
   interaction with `capture_source: gateway_log` captured after the send appears, or the budget
   ends. The poller runs every NS_GATEWAY_POLL_INTERVAL_SECONDS (default 900), so the default
   budget is 30 minutes. The metadata answers are also checked to contain no canary.

Credentials come from the environment only and are never printed: the gateway subscription key
in NS_GATEWAY_CAPTURE_APIM_KEY and a bearer token for the NeuroSphere API (a user holding
`data.read` in the domain) in NS_GATEWAY_CAPTURE_API_TOKEN. Evidence carries ids, counts, status
codes and times only, never prompt or response text and never the canary.

UNVERIFIED (see connectors/reference/azure-monitor/README.md, "Verified sources", row 4): the
operator passes the ARM api-version with --apim-api-version, one whose API diagnostics carry
`largeLanguageModel`; no version is assumed here.

Exit codes: 0 PASS, 1 FAIL, 2 REFUSED (approval, argument, environment or logging precondition;
nothing changed).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple, Protocol
from urllib.parse import quote, urlparse

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # pyright: ignore[reportAttributeAccessIssue]

SCRIPT_VERSION = "1.0.0"
GATE = "PRP-111-gateway-capture"
ARM = "https://management.azure.com"
APIM_KEY_ENV = "NS_GATEWAY_CAPTURE_APIM_KEY"
API_AUTH_ENV = "NS_GATEWAY_CAPTURE_API_TOKEN"
CAPTURE_SOURCE = "gateway_log"
AZ_TIMEOUT_SECONDS = 10 * 60
MAX_COMPLETION_TOKENS = 16
SEND_WINDOW_SLACK = timedelta(minutes=5)
_GOV_HOST_SUFFIXES = (".us",)
_GUID = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._()-]{0,255}$")
_API_VERSION = re.compile(r"^\d{4}-\d{2}-\d{2}(?:-preview)?$")
_DOMAIN_ID = re.compile(r"^commercial:[a-z0-9._-]+:[a-z0-9._-]+:domain:[a-z0-9._/=-]+$")
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


class AzResult(NamedTuple):
    rc: int
    stdout: str
    stderr: str


class AzRunner(Protocol):
    def __call__(self, args: Sequence[str]) -> AzResult: ...


class HttpResult(NamedTuple):
    status: int
    headers: Mapping[str, str]
    body: str


#: (method, url, headers, json body or None) -> result. Tests pass a fake; nothing else calls out.
HttpClient = Callable[[str, str, Mapping[str, str], "dict[str, Any] | None"], HttpResult]


class SubprocessAzRunner:
    """The real runner: resolved `az`, list args, no shell, MSYS path conversion off."""

    def __init__(self, az_path: str) -> None:
        self._az = az_path

    def __call__(self, args: Sequence[str]) -> AzResult:  # pragma: no cover - live only
        env = {**os.environ, "MSYS_NO_PATHCONV": "1", "MSYS2_ARG_CONV_EXCL": "*"}
        proc = subprocess.run(
            [self._az, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=AZ_TIMEOUT_SECONDS,
            check=False,
            shell=False,
            env=env,
        )
        return AzResult(proc.returncode, proc.stdout, proc.stderr)


def _httpx_client(
    method: str, url: str, headers: Mapping[str, str], body: dict[str, Any] | None
) -> HttpResult:  # pragma: no cover - live only
    import httpx

    resp = httpx.request(method, url, headers=dict(headers), json=body, timeout=60.0)
    return HttpResult(resp.status_code, {k.lower(): v for k, v in resp.headers.items()}, resp.text)


class GateError(RuntimeError):
    pass


class RefusedError(RuntimeError):
    pass


# --------------------------------------------------------------------------- arguments


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="PRP-111 gateway capture live gate (operator-approved, read-mostly)."
    )
    ap.add_argument("--subscription", required=True, help="Commercial subscription id (guid)")
    ap.add_argument("--resource-group", required=True, help="resource group of the APIM service")
    ap.add_argument("--apim-name", required=True, help="existing API Management service name")
    ap.add_argument("--api-id", required=True, help="existing APIM API id in front of the model")
    ap.add_argument(
        "--apim-api-version",
        required=True,
        help="ARM api-version whose API diagnostics carry largeLanguageModel",
    )
    ap.add_argument("--gateway-url", required=True, help="https gateway base URL of the service")
    ap.add_argument(
        "--request-path",
        required=True,
        help="path and query of the chat completions call below the gateway URL",
    )
    ap.add_argument("--api-base-url", required=True, help="NeuroSphere API base URL")
    ap.add_argument("--domain-id", required=True, help="domain of the gateway registration")
    ap.add_argument("--budget-minutes", type=int, default=30)
    ap.add_argument("--poll-seconds", type=int, default=60)
    ap.add_argument(
        "--diagnostic-id",
        default=None,
        help="existing API diagnostic to update when --enable-message-logging is given",
    )
    ap.add_argument(
        "--enable-message-logging",
        action="store_true",
        help="apply the printed message-logging change to --diagnostic-id (default: never)",
    )
    return ap


def _is_https_or_loopback(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.hostname:
        return True
    return parsed.scheme == "http" and (parsed.hostname or "") in _LOOPBACK


def check_arguments(args: argparse.Namespace) -> None:
    """Raise :class:`RefusedError` for any target that is not explicit and well formed."""
    if not _GUID.fullmatch(args.subscription):
        raise RefusedError("--subscription must be a subscription id (guid)")
    for flag, value in (
        ("--resource-group", args.resource_group),
        ("--apim-name", args.apim_name),
        ("--api-id", args.api_id),
    ):
        if not _NAME.fullmatch(value):
            raise RefusedError(f"{flag} is not a valid resource name")
    if args.diagnostic_id is not None and not _NAME.fullmatch(args.diagnostic_id):
        raise RefusedError("--diagnostic-id is not a valid resource name")
    if args.enable_message_logging and args.diagnostic_id is None:
        raise RefusedError("--enable-message-logging needs --diagnostic-id (an existing one)")
    if not _API_VERSION.fullmatch(args.apim_api_version):
        raise RefusedError("--apim-api-version must look like YYYY-MM-DD[-preview]")
    gateway = urlparse(args.gateway_url)
    if gateway.scheme != "https" or not gateway.hostname:
        raise RefusedError("--gateway-url must be an https URL")
    if gateway.hostname.lower().endswith(_GOV_HOST_SUFFIXES):
        raise RefusedError(
            "the gateway is in Azure Government, where gateway capture is not_supported"
        )
    if not args.request_path.startswith("/") or "://" in args.request_path:
        raise RefusedError("--request-path must be a path below the gateway URL")
    if not _is_https_or_loopback(args.api_base_url):
        raise RefusedError("--api-base-url must be https (http only for loopback)")
    if not _DOMAIN_ID.fullmatch(args.domain_id):
        raise RefusedError("--domain-id must be a Commercial canonical domain id")
    if args.budget_minutes < 1 or args.poll_seconds < 1:
        raise RefusedError("--budget-minutes and --poll-seconds must be positive")


# --------------------------------------------------------------------------- message logging


def llm_logging_enabled(diagnostic: Mapping[str, Any]) -> bool:
    """True when the diagnostic logs LLM request and response messages."""
    props = diagnostic.get("properties")
    llm = props.get("largeLanguageModel") if isinstance(props, Mapping) else None
    if not isinstance(llm, Mapping):
        return False
    if str(llm.get("logs", "")).lower() != "enabled":
        return False
    for side in ("requests", "responses"):
        part = llm.get(side)
        if not isinstance(part, Mapping) or str(part.get("messages", "")).lower() != "all":
            return False
    return True


def message_logging_change() -> dict[str, Any]:
    """The `largeLanguageModel` block the update sets (README row 4 shape)."""
    return {
        "logs": "enabled",
        "requests": {"messages": "all"},
        "responses": {"messages": "all"},
    }


def _diagnostics_items(payload: Any) -> list[Mapping[str, Any]]:
    if isinstance(payload, Mapping):
        value = payload.get("value")
        if isinstance(value, list):
            return [d for d in value if isinstance(d, Mapping)]  # pyright: ignore[reportUnknownVariableType]
    return []


# --------------------------------------------------------------------------- the gate


@dataclass
class Gate:
    run_az: AzRunner
    http: HttpClient
    args: argparse.Namespace
    apim_key: str = field(repr=False)
    api_token: str = field(repr=False)
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    phases: list[dict[str, Any]] = field(default_factory=lambda: [])
    facts: dict[str, Any] = field(default_factory=lambda: {})
    _canary: str = field(default="", repr=False)

    @property
    def api_path(self) -> str:
        a = self.args
        return (
            f"/subscriptions/{a.subscription}/resourceGroups/{a.resource_group}"
            f"/providers/Microsoft.ApiManagement/service/{a.apim_name}/apis/{a.api_id}"
        )

    def rest(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        url = f"{ARM}{path}?api-version={self.args.apim_api_version}"
        args = ["rest", "--method", method, "--url", url]
        tmp: str | None = None
        if body is not None:
            fd, tmp = tempfile.mkstemp(suffix=".json", prefix="gwcap-body-")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(body, fh)
            args += ["--body", f"@{tmp}"]
        try:
            res = self.run_az(args)
        finally:
            if tmp:
                Path(tmp).unlink(missing_ok=True)
        if res.rc != 0:
            raise GateError(f"az rest {method} failed (rc={res.rc})")
        text = res.stdout.lstrip("﻿")
        return json.loads(text) if text.strip() else None

    def phase(self, name: str, fn: Callable[[], dict[str, Any]]) -> bool:
        print(f"[phase {name}]", flush=True)
        try:
            detail = dict(fn())
            status = str(detail.pop("status", "pass"))
        except RefusedError as exc:
            status, detail = "refused", {"reason": str(exc)[:300]}
        except Exception as exc:
            status, detail = "fail", {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        self.phases.append({"phase": name, "status": status, **detail})
        print(f"[phase {name}] {status}", flush=True)
        return status == "pass"

    # ---- phase 1
    def check_logging(self) -> dict[str, Any]:
        listing = self.rest("GET", f"{self.api_path}/diagnostics")
        items = _diagnostics_items(listing)
        enabled = [str(d.get("name", "")) for d in items if llm_logging_enabled(d)]
        if enabled:
            return {"diagnostics": len(items), "message_logging": enabled}
        change = message_logging_change()
        target = self.args.diagnostic_id or "<existing diagnostic id>"
        print(
            "Message logging is not enabled on this API. The change this script would make "
            f"(only with --diagnostic-id and --enable-message-logging): GET then PUT {ARM}"
            f"{self.api_path}/diagnostics/{target}?api-version={self.args.apim_api_version} "
            f"with properties.largeLanguageModel = {json.dumps(change)}",
            flush=True,
        )
        if not self.args.enable_message_logging:
            raise RefusedError("message logging is off; change printed, nothing applied")
        path = f"{self.api_path}/diagnostics/{self.args.diagnostic_id}"
        current = self.rest("GET", path)
        if not isinstance(current, Mapping) or not isinstance(current.get("properties"), Mapping):
            raise RefusedError("--diagnostic-id does not name an existing diagnostic")
        props = dict(current["properties"])  # pyright: ignore[reportUnknownArgumentType]
        props["largeLanguageModel"] = change
        updated = self.rest("PUT", path, {"properties": props})
        if not isinstance(updated, Mapping) or not llm_logging_enabled(updated):  # pyright: ignore[reportUnknownArgumentType]
            raise GateError("the diagnostic update did not enable message logging")
        return {"diagnostics": len(items), "message_logging": [self.args.diagnostic_id]}

    # ---- phase 2
    def send(self) -> dict[str, Any]:
        self._canary = f"NSCANARY-{uuid.uuid4()}"
        url = self.args.gateway_url.rstrip("/") + self.args.request_path
        body = {
            "messages": [
                {"role": "user", "content": f"Reply with the word ok. Reference {self._canary}"}
            ],
            "max_completion_tokens": MAX_COMPLETION_TOKENS,
        }
        sent_at = self.now()
        result = self.http("POST", url, {"Ocp-Apim-Subscription-Key": self.apim_key}, body)
        self.facts["sent_at"] = sent_at.isoformat()
        self.facts["request_status"] = result.status
        if result.status != 200:
            raise GateError(f"gateway request returned HTTP {result.status}")
        return {"status_code": result.status, "paid_model_calls": 1}

    # ---- phase 3
    def wait_for_capture(self) -> dict[str, Any]:
        sent_at = datetime.fromisoformat(str(self.facts["sent_at"]))
        since = (sent_at - SEND_WINDOW_SLACK).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        domain = quote(self.args.domain_id, safe="")
        url = (
            f"{self.args.api_base_url.rstrip('/')}/api/v1/domains/{domain}/interactions"
            f"?from={quote(since, safe='')}&page_size=100"
        )
        headers = {"Authorization": f"Bearer {self.api_token}"}
        deadline = self.clock() + self.args.budget_minutes * 60
        polls = 0
        while True:
            polls += 1
            result = self.http("GET", url, headers, None)
            if result.status != 200:
                raise GateError(f"interaction metadata route returned HTTP {result.status}")
            if self._canary and self._canary in result.body:
                raise GateError("the canary appeared in a metadata answer")
            found = _gateway_interactions(result.body, sent_at)
            if found:
                return {
                    "polls": polls,
                    "gateway_log_interactions": len(found),
                    "interaction_ids": [str(i.get("interaction_id", "")) for i in found][:5],
                    "redaction_states": sorted({str(i.get("redaction_state")) for i in found}),
                    "parts": sorted(
                        {
                            str(p.get("part"))
                            for i in found
                            for p in (i.get("parts") or [])
                            if isinstance(p, Mapping)
                        }
                    ),
                }
            if self.clock() >= deadline:
                raise GateError(f"no gateway_log interaction after {polls} poll(s)")
            self.sleep(self.args.poll_seconds)


def _gateway_interactions(body: str, sent_at: datetime) -> list[Mapping[str, Any]]:
    """Interactions captured from the gateway log at or after the send (metadata only)."""
    try:
        doc = json.loads(body)
    except ValueError:
        return []
    items = doc.get("items") if isinstance(doc, Mapping) else None
    out: list[Mapping[str, Any]] = []
    for item in items if isinstance(items, list) else []:  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(item, Mapping) or item.get("capture_source") != CAPTURE_SOURCE:
            continue
        try:
            captured = datetime.fromisoformat(str(item.get("captured_at")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if captured >= sent_at:
            out.append(item)  # pyright: ignore[reportUnknownArgumentType]
    return out


def run_gate(gate: Gate) -> tuple[int, dict[str, Any]]:
    code = 0
    if not gate.phase("logging", gate.check_logging):
        code = 2 if gate.phases[-1]["status"] == "refused" else 1
    elif not gate.phase("send", gate.send) or not gate.phase("capture", gate.wait_for_capture):
        code = 1
    result = {0: "PASS", 1: "FAIL", 2: "REFUSED"}[code]
    a = gate.args
    evidence = {
        "gate": GATE,
        "script_version": SCRIPT_VERSION,
        "result": result,
        "cloud": "commercial",
        "apim_name": a.apim_name,
        "api_id": a.api_id,
        "domain_id": a.domain_id,
        "phases": gate.phases,
        "content_in_evidence": False,
    }
    return code, evidence


def _refuse(message: str) -> int:
    print(f"REFUSED: {message}. Nothing was called.", file=sys.stderr)
    return 2


def main(
    argv: list[str] | None = None,
    *,
    runner: AzRunner | None = None,
    http: HttpClient | None = None,
) -> int:
    if os.environ.get("NS_LIVE_APPROVED") != "1":
        return _refuse(
            "gateway_capture_live.py makes a paid model call through a real gateway; set "
            "NS_LIVE_APPROVED=1"
        )
    args = build_parser().parse_args(argv)
    try:
        check_arguments(args)
    except RefusedError as exc:
        return _refuse(str(exc))
    apim_key = os.environ.get(APIM_KEY_ENV, "")
    api_token = os.environ.get(API_AUTH_ENV, "")
    if not apim_key or not api_token:
        return _refuse(f"set {APIM_KEY_ENV} and {API_AUTH_ENV} in the environment")
    if runner is None:
        az_path = shutil.which("az")
        if not az_path:
            return _refuse("the Azure CLI (az) was not found on PATH")
        runner = SubprocessAzRunner(az_path)
    cloud = runner(["cloud", "show", "--query", "name", "-o", "tsv"])
    if cloud.rc != 0 or cloud.stdout.strip() != "AzureCloud":
        print("REFUSED: az is not signed in to AzureCloud (Commercial).", file=sys.stderr)
        return 2
    gate = Gate(
        run_az=runner,
        http=http or _httpx_client,
        args=args,
        apim_key=apim_key,
        api_token=api_token,
    )
    code, evidence = run_gate(gate)
    text = json.dumps(evidence, indent=2)
    for value in (apim_key, api_token, gate._canary):  # pyright: ignore[reportPrivateUsage]
        if value:
            text = text.replace(value, "<redacted>")
    print(text)
    print(f"{evidence['result']}: {GATE}")
    return code


if __name__ == "__main__":
    sys.exit(main())
