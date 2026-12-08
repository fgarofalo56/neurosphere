"""Provision a dedicated probe producer for the ingest e2e runner (PRP-84 item 6).

Compose registers a single producer (``dev-ingest``), and the load uses it, so a probe that shares
it is rate limited. This CLI creates a second producer through the admin producers API
(``POST /api/v1/admin/sources/producers``, services/api/neurosphere_api/admin/sources/producers/
router.py) and writes its credentials to an env file the operator then sources before the run:

    NS_E2E_ADMIN_TOKEN="$(cat temp/<dir>/admin.token)" \\
    uv run python tests/load/ingest_e2e/provision_probe_producer.py \\
        --host http://127.0.0.1:8000 --env-file temp/<dir>/probe.env

The admin token (a role with ``config.manage`` for the customer) comes from the environment only.
The producer secret is shown once by the API; it goes to the env file (owner-only where the OS
supports it, under the gitignored ``temp/`` only) and is never printed, logged or echoed. Only the
producer id and the env-file path are printed.

A host other than 127.0.0.1, ::1 or localhost is refused unless NS_LIVE_APPROVED=1 is set.
A producer scopes by cloud and by the sources it may emit for (the API has no per-domain field);
the probe's events use ``--probe-source``, the only source this producer is registered for.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    # Run as a script, sys.path[0] is this directory, whose profiles.py would shadow the
    # tests/load/profiles package. Drop it and put tests/load first (the run_ingest_e2e pattern).
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != _HERE]
    sys.path.insert(0, str(_HERE.parent))

from ingest_e2e.profiles import is_loopback  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
TEMP_DIR = REPO_ROOT / "temp"
LIVE_APPROVED_ENV = "NS_LIVE_APPROVED"
ENV_ADMIN_TOKEN = "NS_E2E_ADMIN_TOKEN"
ENV_PROBE_PRODUCER_ID = "NS_E2E_PROBE_PRODUCER_ID"
ENV_PROBE_PRODUCER_SECRET_NAME = "NS_E2E_PROBE_PRODUCER_SECRET"
PRODUCERS_PATH = "/api/v1/admin/sources/producers"
DEFAULT_PRODUCER_ID = "e2e-probe"
TIMEOUT_SECONDS = 30.0

#: (url, headers, json body) -> (status code, parsed JSON object or None). Replaceable in tests.
Transport = Callable[[str, Mapping[str, str], Mapping[str, Any]], tuple[int, dict[str, Any] | None]]


def httpx_transport(
    url: str, headers: Mapping[str, str], body: Mapping[str, Any]
) -> tuple[int, dict[str, Any] | None]:
    import httpx

    response = httpx.post(url, headers=dict(headers), json=dict(body), timeout=TIMEOUT_SECONDS)
    try:
        parsed = response.json()
    except ValueError:
        parsed = None
    return response.status_code, parsed if isinstance(parsed, dict) else None


def refusals(host: str, env: Mapping[str, str]) -> list[str]:
    """Why provisioning against ``host`` must not start. Empty for a loopback host."""
    parts = urlsplit(host)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ["--host must be an absolute http(s) URL"]
    if is_loopback(host):
        return []
    if env.get(LIVE_APPROVED_ENV) != "1":
        return [f"a non-loopback host needs {LIVE_APPROVED_ENV}=1 (operator-approved live run)"]
    return []


def env_file_problem(path: Path, temp_dir: Path = TEMP_DIR) -> str | None:
    """Why ``path`` is not an acceptable env file, or None. It must be inside ``temp_dir``."""
    resolved = path.resolve()
    if not resolved.is_relative_to(temp_dir.resolve()):
        return f"--env-file must be under {temp_dir.name}/ (gitignored)"
    if resolved.exists():
        return "--env-file already exists; remove it or choose another path"
    return None


def create_request_body(
    *, producer_id: str, cloud: str, source: str, customer_id: str | None
) -> dict[str, Any]:
    """The ``ProducerCreateRequest`` body (admin/sources/producers/models.py)."""
    body: dict[str, Any] = {
        "producer_id": producer_id,
        "cloud": cloud,
        "sources": {source: "application"},
    }
    if customer_id:
        body["customer_id"] = customer_id
    return body


def write_env_file(path: Path, *, producer_id: str, issued: str) -> None:
    """Create ``path`` (owner-only where supported) with the two NS_E2E_PROBE_PRODUCER_* lines."""
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(f"{ENV_PROBE_PRODUCER_ID}={producer_id}\n")
        handle.write(f"{ENV_PROBE_PRODUCER_SECRET_NAME}={issued}\n")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--host", required=True, help="API base URL (loopback unless live-approved)")
    ap.add_argument("--env-file", required=True, type=Path, help="output env file, under temp/")
    ap.add_argument("--producer-id", default=DEFAULT_PRODUCER_ID)
    ap.add_argument("--cloud", choices=("commercial", "government"), default="commercial")
    ap.add_argument("--probe-source", default="dev-source", help="source the probe emits for")
    ap.add_argument("--customer-id", help="optional echo of the caller's customer")
    return ap


def main(
    argv: list[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    transport: Transport = httpx_transport,
    temp_dir: Path = TEMP_DIR,
) -> int:
    args = build_parser().parse_args(argv)
    env = os.environ if env is None else env

    reasons = refusals(args.host, env)
    problem = env_file_problem(args.env_file, temp_dir)
    if problem:
        reasons.append(problem)
    if reasons:
        for reason in reasons:
            print(f"refused: {reason}", file=sys.stderr)
        return 2
    admin_credential = env.get(ENV_ADMIN_TOKEN)
    if not admin_credential:
        print(f"missing environment variable: {ENV_ADMIN_TOKEN}", file=sys.stderr)
        return 2

    body = create_request_body(
        producer_id=args.producer_id,
        cloud=args.cloud,
        source=args.probe_source,
        customer_id=args.customer_id,
    )
    url = args.host.rstrip("/") + PRODUCERS_PATH
    headers = {"Authorization": f"Bearer {admin_credential}", "Accept": "application/json"}
    try:
        status, parsed = transport(url, headers, body)
    except Exception as exc:  # the class name only: a message could echo request details
        print(f"request failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    if status == 409:
        print(
            f"producer {args.producer_id} already exists; pick another --producer-id",
            file=sys.stderr,
        )
        return 1
    if status != 201 or parsed is None:
        print(f"the API answered HTTP {status}; no producer was provisioned", file=sys.stderr)
        return 1
    issued = parsed.get("secret")
    if parsed.get("producer_id") != args.producer_id or not isinstance(issued, str) or not issued:
        print("the API response did not carry the expected producer", file=sys.stderr)
        return 1

    write_env_file(args.env_file, producer_id=args.producer_id, issued=issued)
    print(f"producer id: {args.producer_id}")
    print(f"env file: {args.env_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
