"""Seed (and check) the north-star governance world through the public API (PRP-109 item 1).

    NS_ENV=local uv run python -m sandbox.demo.governance.seed seed  [--base-url http://127.0.0.1:8000]
    NS_ENV=local uv run python -m sandbox.demo.governance.seed check [--sink-url http://127.0.0.1:8099]

Only public routes are called, with the signed-in operator's bearer token; no store is opened:

* ``PUT /api/v1/admin/system/settings/{notifications,interaction_capture}`` (the stored settings
  the channel and the capture path need);
* ``POST /api/v1/catalog/entities`` (agent, draft agent version, data asset);
* ``POST /api/v1/governance/policy/domains/{domain}/policies`` (the policy, as a DRAFT: publishing
  is an approved action, item 4);
* ``POST /api/v1/admin/notifications/channels`` and ``/subscriptions``.

The capture policy is NOT written here: it stays a ``proposed`` body in the world and item 4
proposes and activates it through ``capture_policy_change`` actions (a second steward approves).

Refused (exit 2, nothing contacted) unless ``NS_ENV`` is exactly ``local`` and the API URL is a
loopback IP written as an IP (``127.0.0.1``, never ``localhost``). Idempotent: an entity that
already exists is reported ``exists`` and not written again.

Authentication: the bearer token of the seeded operator, resolved like ``make demo-check``
(``--token-file`` / ``NS_DEMO_CHECK_TOKEN_FILE`` / ``NS_STAND_IN_TOKEN_FILE``, else the Azure CLI
for the API audience). The token is held in memory only and never printed. The operator needs
``make demo-up OPERATOR_OID=<object id>`` (admin plus the persona roles over the demo domains).

Known constraint (reported, not worked around): the system settings route accepts only its six
original keys, so ``notifications`` and ``interaction_capture`` cannot be stored through any
public route yet. Those two items, and the channel and subscription that need the first, are
reported ``blocked`` and the run exits 4. The bodies are in the world, ready for the day a route
accepts them.

Exit 0 = seeded, 1 = bad arguments, 2 = refused, 3 = a step failed, 4 = blocked by the constraint.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Protocol
from urllib.parse import quote, urlsplit

from sandbox.demo.governance.world import NorthStarWorld, build_north_star_world

__all__ = [
    "EXIT_BLOCKED",
    "EXIT_FAILED",
    "EXIT_REFUSED",
    "ApiResponse",
    "Client",
    "SeedRefusedError",
    "SeedReport",
    "Transport",
    "check_world",
    "main",
    "require_local",
    "seed_world",
]

EXIT_OK: Final = 0
EXIT_USAGE: Final = 1
EXIT_REFUSED: Final = 2
EXIT_FAILED: Final = 3
EXIT_BLOCKED: Final = 4
DEFAULT_BASE_URL: Final = "http://127.0.0.1:8000"
DEFAULT_SINK_URL: Final = "http://127.0.0.1:8099"
ABSENT_ETAG: Final = '"absent"'
REPO: Final = Path(__file__).resolve().parents[3]
_LOOPBACK: Final = frozenset({"127.0.0.1", "::1"})
_TIMEOUT: Final = 30.0
_NOT_CONFIGURED: Final = "notifications_not_configured"


class SeedRefusedError(Exception):
    """The seed will not run here (wrong environment or a non-loopback endpoint)."""


@dataclass(frozen=True, slots=True)
class ApiResponse:
    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    body: Any = None


class Transport(Protocol):
    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> ApiResponse: ...


@dataclass(slots=True)
class SeedReport:
    """One row per item: ``created``, ``exists``, ``blocked``, ``failed`` or ``present`` (check)."""

    rows: list[tuple[str, str, str]] = field(default_factory=list)

    def add(self, item: str, status: str, detail: str = "") -> None:
        self.rows.append((item, status, detail))

    def count(self, status: str) -> int:
        return sum(1 for _, s, _ in self.rows if s == status)

    @property
    def exit_code(self) -> int:
        if self.count("failed") or self.count("missing"):
            return EXIT_FAILED
        if self.count("blocked"):
            return EXIT_BLOCKED
        return EXIT_OK

    def render(self) -> str:
        return "\n".join(
            f"{status:8} {item}" + (f"  ({d})" if d else "") for item, status, d in self.rows
        )


def require_local(environ: Mapping[str, str], base_url: str) -> None:
    """Refuse unless ``NS_ENV`` is exactly ``local`` and the URL is plain-HTTP on a loopback IP."""
    if environ.get("NS_ENV") != "local":
        raise SeedRefusedError("the north-star seed runs only with NS_ENV=local set explicitly")
    parts = urlsplit(base_url)
    if parts.scheme != "http" or parts.hostname not in _LOOPBACK:
        raise SeedRefusedError(
            "the API URL must be http on a loopback IP (127.0.0.1, never localhost)"
        )


def urllib_transport(
    method: str, url: str, headers: Mapping[str, str], body: bytes | None
) -> ApiResponse:
    request = urllib.request.Request(url, data=body, method=method, headers=dict(headers))  # noqa: S310 - loopback http only, checked by require_local
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT) as reply:  # noqa: S310
            raw = reply.read()
            return ApiResponse(reply.status, dict(reply.headers.items()), _json(raw))
    except urllib.error.HTTPError as exc:
        return ApiResponse(exc.code, dict(exc.headers.items()), _json(exc.read()))


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8")) if raw else None
    except ValueError:
        return None


class Client:
    def __init__(self, base_url: str, access: str, transport: Transport) -> None:
        self._base = base_url.rstrip("/")
        authorization = "Bearer " + access
        self._headers = {"Authorization": authorization, "Accept": "application/json"}
        self._transport = transport

    def call(
        self,
        method: str,
        path: str,
        body: Mapping[str, Any] | None = None,
        extra: Mapping[str, str] | None = None,
    ) -> ApiResponse:
        headers = dict(self._headers)
        data: bytes | None = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        headers.update(extra or {})
        return self._transport(method, self._base + path, headers, data)


def _p(value: str) -> str:
    return quote(value, safe=":")


def _mentions(response: ApiResponse, reason: str) -> bool:
    return reason in json.dumps(response.body, default=str)


def _ensure(
    client: Client,
    report: SeedReport,
    item: str,
    get_path: str,
    post_path: str,
    body: Mapping[str, Any],
    *,
    blocked_reason: str | None = None,
) -> None:
    found = client.call("GET", get_path)
    if found.status == 200:
        report.add(item, "exists")
        return
    if found.status != 404:
        report.add(item, "failed", f"lookup answered {found.status}")
        return
    made = client.call("POST", post_path, body)
    if made.status in (200, 201):
        report.add(item, "created")
    elif made.status == 409 and blocked_reason and _mentions(made, blocked_reason):
        report.add(item, "blocked", blocked_reason)
    else:
        report.add(item, "failed", f"create answered {made.status}")


def _ensure_setting(client: Client, report: SeedReport, key: str, body: Mapping[str, Any]) -> None:
    item = f"setting:{key}"
    path = f"/api/v1/admin/system/settings/{key}"
    view = client.call("GET", path)
    if view.status in (404, 422):  # unknown_setting_key: the route lists only the original keys
        report.add(item, "blocked", "no public route stores this setting key yet")
        return
    if view.status != 200:
        report.add(item, "failed", f"lookup answered {view.status}")
        return
    if view.headers.get("ETag") or view.headers.get("etag"):
        report.add(item, "exists")
        return
    written = client.call("PUT", path, body, {"If-Match": ABSENT_ETAG})
    if written.status in (200, 201):
        report.add(item, "created", "restart the api and workers: stored settings apply at start")
    else:
        report.add(item, "failed", f"store answered {written.status}")


def seed_world(world: NorthStarWorld, client: Client) -> SeedReport:
    """Apply the world through the API. Order: settings, catalog, policy, channel, subscription."""
    report = SeedReport()
    _ensure_setting(client, report, "notifications", world.notifications_setting)
    _ensure_setting(client, report, "interaction_capture", world.interaction_capture_setting)
    entities = "/api/v1/catalog/entities"
    for item, doc in (
        ("agent", world.agent),
        ("agent_version", world.agent_version),
        ("data_asset", world.data_asset),
    ):
        _ensure(client, report, item, f"{entities}/{_p(str(doc['id']))}", entities, doc)
    policies = f"/api/v1/governance/policy/domains/{_p(world.domain_id)}/policies"
    policy_id = str(world.policy_create["policy_id"])
    _ensure(client, report, "policy", f"{policies}/{policy_id}", policies, world.policy_create)
    notifications = "/api/v1/admin/notifications"
    channel_id = str(world.channel["channel_id"])
    _ensure(
        client,
        report,
        "channel",
        f"{notifications}/channels/{channel_id}",
        f"{notifications}/channels",
        world.channel,
        blocked_reason=_NOT_CONFIGURED,
    )
    channel_row = next(status for item, status, _ in report.rows if item == "channel")
    if channel_row in ("blocked", "failed"):
        report.add("subscription", "blocked", "its channel is not stored")
    else:
        subscription_id = str(world.subscription["subscription_id"])
        _ensure(
            client,
            report,
            "subscription",
            f"{notifications}/subscriptions/{subscription_id}",
            f"{notifications}/subscriptions",
            world.subscription,
        )
    return report


def check_world(
    world: NorthStarWorld, client: Client, sink_url: str, transport: Transport
) -> SeedReport:
    """Every seeded id answers through the API and the sink is reachable."""
    report = SeedReport()
    entities = "/api/v1/catalog/entities"
    paths = {
        "agent": f"{entities}/{_p(world.agent_id)}",
        "agent_version": f"{entities}/{_p(world.agent_version_id)}",
        "data_asset": f"{entities}/{_p(world.asset_id)}",
        "policy": (
            f"/api/v1/governance/policy/domains/{_p(world.domain_id)}/policies/"
            + str(world.policy_create["policy_id"])
        ),
        "channel": f"/api/v1/admin/notifications/channels/{world.channel['channel_id']}",
        "subscription": (
            f"/api/v1/admin/notifications/subscriptions/{world.subscription['subscription_id']}"
        ),
    }
    for item, path in paths.items():
        answer = client.call("GET", path)
        report.add(item, "present" if answer.status == 200 else "missing", f"HTTP {answer.status}")
    try:
        sink = transport("GET", sink_url.rstrip("/") + "/healthz", {}, None)
        report.add("sink", "present" if sink.status == 200 else "missing", f"HTTP {sink.status}")
    except OSError as exc:
        report.add("sink", "missing", type(exc).__name__)
    return report


def _resolve_token(token_file: str | None, environ: Mapping[str, str]) -> str:
    """The operator token, resolved by ``make demo-check``'s resolver (loaded lazily by path)."""
    path = REPO / "scripts" / "sandbox" / "sbx_demo_check.py"
    spec = importlib.util.spec_from_file_location("sbx_demo_check_for_north_star", path)
    if spec is None or spec.loader is None:
        raise SeedRefusedError("scripts/sandbox/sbx_demo_check.py cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    try:
        return str(module.resolve_token(token_file, environ))
    except Exception as exc:  # the resolver's GuardError names the fix and never a token
        raise SeedRefusedError(str(exc)) from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Seed or check the north-star governance world.")
    parser.add_argument("command", choices=("seed", "check"))
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--sink-url", default=DEFAULT_SINK_URL)
    parser.add_argument("--token-file", default=None)
    parser.add_argument("--cloud", choices=("commercial", "government"), default="commercial")
    parser.add_argument("--customer", default="synthco")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    transport: Transport = urllib_transport,
    signin: Callable[[str | None, Mapping[str, str]], str] | None = None,
) -> int:
    env = os.environ if environ is None else environ
    try:
        args = build_parser().parse_args(argv)
    except SystemExit:
        return EXIT_USAGE
    try:
        require_local(env, args.base_url)
        access = (signin or _resolve_token)(args.token_file, env)
    except SeedRefusedError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    world = build_north_star_world(args.cloud, args.customer)
    client = Client(args.base_url, access, transport)
    if args.command == "seed":
        report = seed_world(world, client)
    else:
        report = check_world(world, client, args.sink_url, transport)
    print(report.render())
    if report.exit_code == EXIT_BLOCKED:
        print(
            "BLOCKED: the notifications and interaction_capture stored settings have no public "
            "write route yet; see sandbox/demo/governance/README.md",
            file=sys.stderr,
        )
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
