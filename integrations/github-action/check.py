"""NeuroSphere registration check client for CI pipelines (PRP-129). Standard library only.

Run by ``action.yml``; every input arrives as an ``NS_INPUT_*`` environment variable, never on the
command line. Flow, per ``docs/integrations/cicd-verification.md``:

1. Ask the GitHub runner for an OIDC token (``ACTIONS_ID_TOKEN_REQUEST_URL`` plus
   ``&audience=...``, bearer ``ACTIONS_ID_TOKEN_REQUEST_TOKEN``, field ``value``). The job needs
   ``permissions: id-token: write``.
2. Exchange it at ``<authority>/<tenant>/oauth2/v2.0/token`` (client credentials with
   ``client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-bearer``) for an
   access token to ``<api scope>``. ``AADSTS70021`` right after a federated credential was
   created is retried a few times (propagation).
3. POST a ``RegistrationCheckRequest`` to ``<api-url>/api/v1/governance/checks/registration``.

Exit codes: the API's ``exit_code`` (0 pass or decided warning, 1 fail, 2 could not decide).
Anything that is not a well-formed answer (network error, timeout, redirect, 401, 403, 404, 429,
5xx, an oversized or malformed body) exits 2, never 0. ``fail-on-unknown: false`` turns only an
API answer of exit 2 into 0. No secret is read: the credential is the workflow's own OIDC token,
which is held in memory only and is never printed, written to an output or passed to another
process.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

API_PATH = "/api/v1/governance/checks/registration"
MAX_RESPONSE_BYTES = 65536
AUTHORITIES = {
    "commercial": "https://login.microsoftonline.com",
    "government": "https://login.microsoftonline.us",
}
AUDIENCES = {
    "commercial": "api://AzureADTokenExchange",
    "government": "api://AzureADTokenExchangeUSGov",
}
EXCHANGE_GRANT = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
#: "No matching federated identity record found" right after the credential was created (D).
PROPAGATION_ERROR = re.compile(r"AADSTS70021(?![0-9])")
_SAFE = re.compile(r"^[A-Za-z0-9._/-]{1,256}$")
_TENANT = re.compile(r"^[A-Za-z0-9.-]{1,128}$")
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


class CheckError(Exception):
    """A failure that maps to exit 2; ``code`` is a short machine code, never a value."""

    def __init__(self, code: str, hint: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.hint = hint


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Redirects are refused (a token is never sent to another URL)."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


@dataclass(frozen=True)
class Config:
    api_url: str
    api_scope: str
    tenant_id: str
    client_id: str
    cloud: str
    authority: str
    audience: str
    agent_id: str | None
    agent_version_id: str | None
    semver: str | None
    config_hash: str | None
    environment: str
    run_ref: str
    fail_on_unknown: bool
    timeout: float


def _env(name: str) -> str | None:
    value = os.environ.get("NS_INPUT_" + name, "").strip()
    return value or None


def _https_or_loopback(url: str, field: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme == "https" and parsed.hostname:
        return url.rstrip("/")
    if parsed.scheme == "http" and parsed.hostname in _LOOPBACK:
        return url.rstrip("/")
    raise CheckError("invalid_" + field, f"{field} must be an https URL")


def _hash_file(path: str) -> str:
    digest = hashlib.sha256()
    # The file must lie inside the workspace (the checked-out repository).
    workspace = os.path.realpath(os.environ.get("GITHUB_WORKSPACE") or os.getcwd())
    resolved = os.path.realpath(os.path.join(workspace, path))
    if os.path.commonpath([workspace, resolved]) != workspace:
        raise CheckError("config_file_outside_workspace", "config-file must be in the workspace")
    try:
        with open(resolved, "rb") as handle:
            for block in iter(lambda: handle.read(65536), b""):
                digest.update(block)
    except OSError:
        raise CheckError("config_file_unreadable", "config-file could not be read") from None
    return "sha256:" + digest.hexdigest()


def _run_ref() -> str:
    explicit = _env("RUN_REF")
    if explicit is None:
        parts = [
            os.environ.get("GITHUB_REPOSITORY", "local"),
            "runs",
            os.environ.get("GITHUB_RUN_ID", "0"),
            os.environ.get("GITHUB_RUN_ATTEMPT", "1"),
        ]
        explicit = "/".join(parts)
    if not _SAFE.fullmatch(explicit):
        raise CheckError("invalid_run_ref", "run-ref allows letters, digits and . _ / -")
    return explicit


def load_config() -> Config:
    cloud = (_env("CLOUD") or "commercial").lower()
    if cloud not in AUTHORITIES:
        raise CheckError("invalid_cloud", "cloud must be commercial or government")
    api_url = _env("API_URL")
    api_scope = _env("API_SCOPE")
    tenant_id = _env("TENANT_ID")
    client_id = _env("CLIENT_ID")
    if api_url is None or api_scope is None or tenant_id is None or client_id is None:
        raise CheckError(
            "missing_input", "api-url, api-scope, tenant-id and client-id are required"
        )
    if not _TENANT.fullmatch(tenant_id):
        raise CheckError("invalid_tenant_id", "tenant-id is a GUID or a domain name")
    agent_id = _env("AGENT_ID")
    agent_version_id = _env("AGENT_VERSION_ID")
    if agent_id is None and agent_version_id is None:
        raise CheckError("missing_input", "set agent-id or agent-version-id")
    config_hash = _env("CONFIG_HASH")
    config_file = _env("CONFIG_FILE")
    if config_hash is None and config_file is not None:
        config_hash = _hash_file(config_file)
    fail_on_unknown = (_env("FAIL_ON_UNKNOWN") or "true").lower()
    if fail_on_unknown not in ("true", "false"):
        raise CheckError("invalid_fail_on_unknown", "fail-on-unknown is true or false")
    try:
        timeout = float(_env("TIMEOUT_SECONDS") or "30")
    except ValueError:
        raise CheckError("invalid_timeout", "timeout-seconds is a number") from None
    return Config(
        api_url=_https_or_loopback(api_url, "api_url"),
        api_scope=api_scope,
        tenant_id=tenant_id,
        client_id=client_id,
        cloud=cloud,
        authority=_https_or_loopback(_env("AUTHORITY_HOST") or AUTHORITIES[cloud], "authority"),
        audience=_env("AUDIENCE") or AUDIENCES[cloud],
        agent_id=agent_id,
        agent_version_id=agent_version_id,
        semver=_env("SEMVER"),
        config_hash=config_hash,
        environment=_env("ENVIRONMENT") or "production",
        run_ref=_run_ref(),
        fail_on_unknown=fail_on_unknown == "true",
        timeout=max(1.0, min(timeout, 120.0)),
    )


# -- HTTP ------------------------------------------------------------------------------------


def _send(request: urllib.request.Request, timeout: float) -> tuple[int, bytes]:
    """One request with one retry on a connection error only; never follows a redirect."""
    for attempt in (1, 2):
        try:
            with _OPENER.open(request, timeout=timeout) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
                return response.status, body
        except urllib.error.HTTPError as exc:
            body = exc.read(MAX_RESPONSE_BYTES + 1) if exc.fp is not None else b""
            return exc.code, body
        except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
            reason = getattr(exc, "reason", exc)
            retryable = isinstance(reason, ConnectionError | OSError) and not isinstance(
                reason, socket.timeout | TimeoutError
            )
            if attempt == 1 and retryable:
                time.sleep(1.0)
                continue
            raise CheckError("network_error", "the endpoint could not be reached") from None
    raise CheckError("network_error", "the endpoint could not be reached")  # pragma: no cover


def _json(body: bytes, code: str) -> Any:
    if len(body) > MAX_RESPONSE_BYTES:
        raise CheckError(code + "_too_large")
    try:
        return json.loads(body)
    except ValueError:
        raise CheckError(code + "_malformed") from None


def github_oidc_token(audience: str, timeout: float) -> str:
    url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL")
    request_token = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not request_token:
        raise CheckError("oidc_unavailable", "the job needs `permissions: id-token: write`")
    joiner = "&" if "?" in url else "?"
    full = url + joiner + "audience=" + urllib.parse.quote(audience, safe="")
    _https_or_loopback(full, "oidc_url")
    request = urllib.request.Request(  # noqa: S310 - scheme checked above
        full,
        headers={
            "Authorization": "Bearer " + request_token,
            "Accept": "application/json; api-version=2.0",
        },
    )
    status, body = _send(request, timeout)
    if status != 200:
        raise CheckError(f"oidc_http_{status}")
    document = _json(body, "oidc")
    value = document.get("value") if isinstance(document, dict) else None
    if not isinstance(value, str) or not value:
        raise CheckError("oidc_malformed")
    return value


def exchange(config: Config, assertion: str, *, attempts: int = 4, wait: float = 5.0) -> str:
    """Client credentials with the OIDC token as client assertion; retry AADSTS70021 only."""
    url = f"{config.authority}/{config.tenant_id}/oauth2/v2.0/token"
    form = urllib.parse.urlencode(
        {
            "client_id": config.client_id,
            "scope": config.api_scope,
            "client_assertion_type": EXCHANGE_GRANT,
            "client_assertion": assertion,
            "grant_type": "client_credentials",
        }
    ).encode("ascii")
    for attempt in range(1, attempts + 1):
        request = urllib.request.Request(  # noqa: S310 - authority checked in load_config
            url,
            data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        status, body = _send(request, config.timeout)
        if status == 200:
            document = _json(body, "token")
            access = document.get("access_token") if isinstance(document, dict) else None
            if not isinstance(access, str) or not access:
                raise CheckError("token_malformed")
            return access
        text = body[:4096].decode("utf-8", "replace")
        if PROPAGATION_ERROR.search(text) and attempt < attempts:
            time.sleep(wait)
            continue
        raise CheckError(f"token_http_{status}", "check the federated credential subject")
    raise CheckError("token_unavailable")  # pragma: no cover


def request_body(config: Config) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "agent_id": config.agent_id,
        "agent_version_id": config.agent_version_id,
        "semver": config.semver,
        "config_hash": config.config_hash,
        "environment": config.environment,
        "pipeline": {"provider": "github_actions", "run_ref": config.run_ref},
    }


_PAIRS = {"pass": {0}, "fail": {1}, "warn": {0, 2}}


def validate_answer(document: Any) -> dict[str, Any]:
    if not isinstance(document, dict):
        raise CheckError("answer_malformed")
    result, code = document.get("result"), document.get("exit_code")
    if result not in _PAIRS or code not in _PAIRS[result]:
        raise CheckError("answer_malformed")
    checks = document.get("checks")
    if not isinstance(checks, list) or not all(
        isinstance(c, dict) and isinstance(c.get("check"), str) for c in checks
    ):
        raise CheckError("answer_malformed")
    if not isinstance(document.get("check_id"), str):
        raise CheckError("answer_malformed")
    return document


def ask(config: Config, access: str) -> dict[str, Any]:
    request = urllib.request.Request(  # noqa: S310 - api_url checked in load_config
        config.api_url + API_PATH,
        data=json.dumps(request_body(config)).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + access,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    status, body = _send(request, config.timeout)
    if status != 200:
        raise CheckError(f"http_{status}")
    return validate_answer(_json(body, "answer"))


# -- outputs ---------------------------------------------------------------------------------


def _reasons(document: dict[str, Any]) -> str:
    parts = []
    for check in document.get("checks", []):
        name = str(check.get("check", ""))
        status = str(check.get("status", ""))
        reason = str(check.get("reason_code", ""))
        if re.fullmatch(r"[a-z_]{1,64}", name + status + reason.replace("_", "")):
            parts.append(f"{name}={status}:{reason}")
    return ",".join(parts)


CHECK_ID = re.compile(r"chk-[0-9a-f]{32}")


def write_outputs(values: dict[str, str]) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            handle.write(f"{key}={value}\n")


def run() -> int:
    try:
        config = load_config()
        assertion = github_oidc_token(config.audience, config.timeout)
        access = exchange(config, assertion)
        document = ask(config, access)
    except CheckError as exc:
        print(f"::error title=NeuroSphere registration check::{exc.code} {exc.hint}".rstrip())
        write_outputs({"result": "error", "exit-code": "2", "check-id": "", "reasons": exc.code})
        return 2
    except Exception as exc:
        # Any other failure is "could not decide" (exit 2). Only the exception type is printed:
        # a message could carry a URL or response text.
        print(f"::error title=NeuroSphere registration check::client_error {type(exc).__name__}")
        write_outputs(
            {"result": "error", "exit-code": "2", "check-id": "", "reasons": "client_error"}
        )
        return 2
    code = int(document["exit_code"])
    reasons = _reasons(document)
    check_id = str(document["check_id"])
    if not CHECK_ID.fullmatch(check_id):
        # Never write an unexpected value into GITHUB_OUTPUT (one line per key).
        check_id = ""
    print(f"NeuroSphere registration check {check_id}: {document['result']} (exit {code})")
    for part in reasons.split(","):
        if part:
            print("  " + part)
    print("A pass reports recorded state; it is not an approval.")
    write_outputs(
        {
            "result": str(document["result"]),
            "exit-code": str(code),
            "check-id": check_id,
            "reasons": reasons,
        }
    )
    if code == 2 and not config.fail_on_unknown:
        print("::warning title=NeuroSphere registration check::could not decide; fail-on-unknown")
        return 0
    return code


if __name__ == "__main__":
    sys.exit(run())
