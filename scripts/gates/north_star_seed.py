"""Seed the hosted north-star test domain through the public API (PRP-109 item 5, clarification 11).

    NS_LIVE_APPROVED=1 NS_ENTRA_TENANT_ID=<guid> NS_ENTRA_CLIENT_ID=<guid> \
      uv run python scripts/gates/north_star_seed.py --base-url <frontend or API origin> \
      --customer-id <the deployment's own customer id> \
      [--endpoint-secret-uri <Key Vault secret URI> --hmac-secret-uri <Key Vault secret URI> \
       --allowed-host <bare DNS host of the webhook>]

What it creates, all through public routes as the signed-in operator (no store is ever opened):

* the dedicated, removable domain ``north-star-acceptance`` under the deployment's own customer id
  (never ``synthco``);
* one labelled test agent, its DRAFT agent version and one data asset (``sensitivity_categories:
  [pii]``), through the catalog;
* the governance policy ``north-star-pii-in-prompts`` as a DRAFT (publishing is an approved action);
* the notification channel as a WEBHOOK whose endpoint and signing material are operator-supplied
  Key Vault secret REFERENCES, plus the ``domain_steward`` subscription. With no endpoint
  reference the channel and subscription are skipped and the run says scenario step S6 will be OPEN;
* the ``notifications`` stored setting (the egress allow-list a channel needs) only when none is
  stored yet; a stored one is never replaced.

The capture policy is NEVER written: its ``proposed`` body goes to a file for the operator, and
capture is enabled only by an approved ``capture_policy_change`` (two stewards). The stored
``interaction_capture`` setting is applied later by the operator through the settings route.

Order of refusals (exit 2, nothing contacted): ``NS_LIVE_APPROVED`` must be exactly ``1``, the
customer id must be set and not ``synthco``, the base URL must be https, the Key Vault references
and host must be well formed and on the deployment's cloud, then the token resolves. The token is
held in memory only and is never printed. Idempotent: an object that exists is reported ``exists``.

Exit 0 = seeded (or already there), 1 = bad arguments, 2 = refused, 3 = a step failed,
4 = blocked (the operator must act, for example the notifications allow-list already exists).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Protocol
from urllib.parse import quote, urlsplit

__all__ = [
    "DOMAIN_SLUG",
    "EXIT_BLOCKED",
    "EXIT_FAILED",
    "EXIT_REFUSED",
    "ApiResponse",
    "Client",
    "HostedWorld",
    "Report",
    "SeedRefusedError",
    "Transport",
    "build_hosted_world",
    "main",
    "require_live",
    "seed_world",
]

EXIT_OK: Final = 0
EXIT_USAGE: Final = 1
EXIT_REFUSED: Final = 2
EXIT_FAILED: Final = 3
EXIT_BLOCKED: Final = 4
REPO: Final = Path(__file__).resolve().parents[2]
DEFAULT_CAPTURE_POLICY_OUT: Final = REPO / "temp" / "north-star" / "capture-policy.proposed.json"
ABSENT_ETAG: Final = '"absent"'
_TIMEOUT: Final = 30.0

DOMAIN_SLUG: Final = "north-star-acceptance"
#: The id source segment of platform-created objects (``<cloud>:<customer>:neurosphere:...``).
ID_SOURCE: Final = "neurosphere"
DEFAULT_SOURCE_ID: Final = "north-star-acceptance-source"
AGENT_SLUG: Final = "north-star-test-agent"
VERSION_SLUG: Final = "north-star-test-agent-v1"
ASSET_SLUG: Final = "north-star-test-claims-store"
POLICY_ID: Final = "north-star-pii-in-prompts"
CAPTURE_POLICY_ID: Final = "north-star-capture"
CHANNEL_ID: Final = "north-star-webhook"
SUBSCRIPTION_ID: Final = "north-star-steward-violations"
SCHEMA_VERSION: Final = "1.0.0"
REGIONS: Final = {"commercial": "eastus2", "government": "usgovvirginia"}
_VAULT_SUFFIX: Final = {"commercial": "vault.azure.net", "government": "vault.usgovcloudapi.net"}
_CREATED_AT: Final = "2026-09-01T00:00:00Z"
_SEMVER: Final = "0.1.0"
_LABELS: Final = ["north-star", "synthetic", "test"]
_CAPTURE_PARTS: Final = ("prompt", "response")
_CONTENT_CATEGORIES: Final = ("us_ssn", "email_address")
_RETENTION_CLASS: Final = "synthetic-demo"
_SECRET_URI: Final = re.compile(
    r"^https://[a-z][a-z0-9-]{1,22}[a-z0-9]\.(vault\.azure\.net|vault\.usgovcloudapi\.net)"
    r"/secrets/[A-Za-z0-9-]{1,127}(/[0-9a-f]{32})?$"
)
_HOST: Final = re.compile(
    r"^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z]([a-z0-9-]{0,61}[a-z0-9])?$"
)
_CUSTOMER: Final = re.compile(r"^[a-z0-9._-]{1,128}$")
_SIGNIN_SCRIPT: Final = REPO / "scripts" / "sandbox" / "sbx_demo_check.py"


class SeedRefusedError(Exception):
    """The script will not run here (approval, target or input refused). Nothing was contacted."""


@dataclass(frozen=True, slots=True)
class ApiResponse:
    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    body: Any = None


class Transport(Protocol):
    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> ApiResponse: ...


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8")) if raw else None
    except ValueError:
        return None


def urllib_transport(
    method: str, url: str, headers: Mapping[str, str], body: bytes | None
) -> ApiResponse:
    if urlsplit(url).scheme != "https":
        raise SeedRefusedError("only https URLs are called")
    request = urllib.request.Request(url, data=body, method=method, headers=dict(headers))  # noqa: S310 - https only, checked above
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT) as reply:  # noqa: S310
            return ApiResponse(reply.status, dict(reply.headers.items()), _json(reply.read()))
    except urllib.error.HTTPError as exc:
        return ApiResponse(exc.code, dict(exc.headers.items()), _json(exc.read()))


class Client:
    """Bearer-token JSON client. The token never appears in ``repr`` or any output."""

    def __init__(self, base_url: str, access: str, transport: Transport) -> None:
        self._base = base_url.rstrip("/")
        self._headers = {"Authorization": "Bearer " + access, "Accept": "application/json"}
        self._transport = transport

    def __repr__(self) -> str:
        return "Client(<redacted>)"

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


def etag_of(response: ApiResponse) -> str | None:
    for name, value in response.headers.items():
        if name.lower() == "etag" and value:
            return value
    return None


def p(value: str) -> str:
    """Path-encode an id (colons stay literal, as the routes' path patterns expect)."""
    return quote(value, safe=":")


@dataclass(slots=True)
class Report:
    """One row per object: created, exists, skipped, blocked, failed (and kept/removed/absent)."""

    rows: list[tuple[str, str, str]] = field(default_factory=list)

    def add(self, item: str, status: str, detail: str = "") -> None:
        self.rows.append((item, status, detail))

    def count(self, status: str) -> int:
        return sum(1 for _, s, _ in self.rows if s == status)

    def status_of(self, item: str) -> str | None:
        return next((s for i, s, _ in self.rows if i == item), None)

    @property
    def exit_code(self) -> int:
        if self.count("failed"):
            return EXIT_FAILED
        if self.count("blocked"):
            return EXIT_BLOCKED
        return EXIT_OK

    def render(self) -> str:
        return "\n".join(f"{s:8} {i}" + (f"  ({d})" if d else "") for i, s, d in self.rows)


@dataclass(frozen=True, slots=True)
class HostedWorld:
    """Every body of the hosted test domain, plus its stable ids."""

    cloud: str
    customer: str
    domain_id: str
    agent_id: str
    version_id: str
    asset_id: str
    domain: dict[str, Any]
    agent: dict[str, Any]
    agent_version: dict[str, Any]
    data_asset: dict[str, Any]
    policy_create: dict[str, Any]
    #: ``proposed``, never active; written to a file, not to the API.
    capture_policy: dict[str, Any]
    #: ``None`` when no endpoint reference was supplied (scenario step S6 stays OPEN).
    channel: dict[str, Any] | None
    subscription: dict[str, Any] | None
    notifications_setting: dict[str, Any] | None
    allowed_host: str | None


def _digest(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def check_secret_uri(uri: str, cloud: str, flag: str) -> str:
    if not _SECRET_URI.fullmatch(uri) or not urlsplit(uri).hostname:
        raise SeedRefusedError(f"{flag} must be a Key Vault secret identifier")
    if not (urlsplit(uri).hostname or "").endswith("." + _VAULT_SUFFIX[cloud]):
        raise SeedRefusedError(f"{flag} is not on the {cloud} cloud's vault host")
    return uri


def _detector_set_version() -> str:
    try:
        from neurosphere_core.classification import DEFAULT_SET_VERSION
    except ImportError:
        raise SeedRefusedError(
            "neurosphere_core is not importable; run with `uv run python scripts/gates/"
            "north_star_seed.py ...`. Nothing was contacted."
        ) from None
    return str(DEFAULT_SET_VERSION)


def build_hosted_world(
    cloud: str,
    customer: str,
    *,
    region: str | None = None,
    source_id: str = DEFAULT_SOURCE_ID,
    allowed_host: str | None = None,
    endpoint_secret_uri: str | None = None,
    hmac_secret_uri: str | None = None,
    detector_set_version: str | None = None,
) -> HostedWorld:
    """Pure and deterministic: no network, clock or random source."""
    if cloud not in REGIONS:
        raise SeedRefusedError("--cloud must be commercial or government")
    if not customer or not _CUSTOMER.fullmatch(customer):
        raise SeedRefusedError("--customer-id is required (the deployment's own customer id)")
    if customer == "synthco":
        raise SeedRefusedError(
            "the hosted north-star domain lives under the deployment's own customer id, "
            "never the synthetic synthco"
        )

    def cid(type_: str, slug: str) -> str:
        return f"{cloud}:{customer}:{ID_SOURCE}:{type_}:{slug}"

    domain_id = cid("domain", DOMAIN_SLUG)
    agent_id = cid("agent", AGENT_SLUG)
    version_id = cid("agent_version", VERSION_SLUG)
    asset_id = cid("grounding_source", ASSET_SLUG)
    region_name = region or REGIONS[cloud]

    def common(ident: str, entity_type: str, lifecycle: str) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "id": ident,
            "entity_type": entity_type,
            "version": 1,
            "etag": '"ns-' + _digest(ident)[:16] + '"',
            "lifecycle_status": lifecycle,
            "created_at": _CREATED_AT,
            "updated_at": _CREATED_AT,
            "cloud": cloud,
            "customer_id": customer,
        }

    domain = {
        "schema_version": SCHEMA_VERSION,
        "domain_id": domain_id,
        "display_name": "North Star acceptance (test domain)",
        "classification": "internal",
        "residency_region": region_name,
        "status": "active",
        "is_control_domain": False,
    }
    agent = common(agent_id, "agent", "draft")
    agent.update(
        domain_id=domain_id,
        classification="internal",
        display_name="North Star acceptance test agent",
        description="Labelled test agent for the north-star acceptance run (synthetic prompts).",
        agent_kind="assistant",
        platform="foundry",
        source_id=source_id,
        external_agent_id=f"ext-{AGENT_SLUG}",
        current_version_id=version_id,
        residency_region=region_name,
        tags=list(_LABELS),
        capabilities=["claims.reply"],
        environment="development",
    )
    version = common(version_id, "agent_version", "draft")
    version.update(
        domain_id=domain_id,
        agent_id=agent_id,
        version_label=f"v{_SEMVER}",
        semver=_SEMVER,
        config_hash="sha256:" + _digest(version_id),
        tags=list(_LABELS),
        capabilities=["claims.reply"],
    )
    asset = common(asset_id, "grounding_source", "active")
    asset.update(
        domain_id=domain_id,
        display_name="North Star test claims store",
        asset_kind="database",
        source_id="north-star-acceptance-store",
        classification="confidential",
        contains_personal_data=True,
        sensitivity_categories=["pii"],
        residency_geography="united_states",
        tags=list(_LABELS),
        environment="development",
    )
    rules: list[dict[str, Any]] = [
        {
            "rule_id": "no-ssn-or-email-in-prompts",
            "kind": "content_rule",
            "severity": "high",
            "applies_to": {"entity_ids": [agent_id]},
            "params": {
                "detected_categories": list(_CONTENT_CATEGORIES),
                "min_count": 1,
                "parts": list(_CAPTURE_PARTS),
                "window_minutes": 60,
            },
        },
        {
            "rule_id": "pii-needs-approved-agent-version",
            "kind": "data_sensitivity_access",
            "severity": "high",
            "applies_to": {"entity_ids": [agent_id]},
            "params": {
                "sensitivity_categories": ["pii"],
                "access": "read_or_write",
                "allowed_when": "agent_version_approved",
            },
        },
    ]
    policy_create = {
        "policy_id": POLICY_ID,
        "display_name": "North Star: PII in prompts (test)",
        "mode": "audit",
        "severity": "high",
        "rules": rules,
    }
    capture = {
        "schema_version": "1.0.0",
        "capture_policy_id": CAPTURE_POLICY_ID,
        "version": 1,
        "display_name": "North Star acceptance capture (test domain only)",
        "cloud": cloud,
        "customer_id": customer,
        "domain_id": domain_id,
        "source_ids": [source_id],
        "parts": list(_CAPTURE_PARTS),
        "detector_set_version": detector_set_version or _detector_set_version(),
        "redaction_mode": "redact_all_detections",
        "kept_categories": [],
        "sampling": {"rate": 1.0, "max_per_minute": 60},
        "max_part_chars": 8192,
        "retention_class": _RETENTION_CLASS,
        "retention_days": 7,
        "state": "proposed",
    }

    channel: dict[str, Any] | None = None
    subscription: dict[str, Any] | None = None
    setting: dict[str, Any] | None = None
    if endpoint_secret_uri:
        if not allowed_host or not _HOST.fullmatch(allowed_host):
            raise SeedRefusedError("--allowed-host must be a bare lowercase DNS host name")
        if not hmac_secret_uri:
            raise SeedRefusedError("--hmac-secret-uri is required with --endpoint-secret-uri")
        endpoint = check_secret_uri(endpoint_secret_uri, cloud, "--endpoint-secret-uri")
        signing = check_secret_uri(hmac_secret_uri, cloud, "--hmac-secret-uri")
        channel = {
            "schema_version": SCHEMA_VERSION,
            "channel_id": CHANNEL_ID,
            "cloud": cloud,
            "customer_id": customer,
            "domain_id": domain_id,
            "display_name": "North Star acceptance webhook",
            "kind": "webhook",
            "allowed_host": allowed_host,
            "endpoint_credential": {"kind": "key_vault_secret", "secret_uri": endpoint},
            "hmac_credential": {"kind": "key_vault_secret", "secret_uri": signing},
            "local_sink": False,
            "enabled": True,
        }
        subscription = {
            "schema_version": SCHEMA_VERSION,
            "subscription_id": SUBSCRIPTION_ID,
            "cloud": cloud,
            "customer_id": customer,
            "domain_id": domain_id,
            "channel_id": CHANNEL_ID,
            "event_classes": ["policy_violation_opened"],
            "audience_roles": ["domain_steward"],
            "min_severity": "low",
            "enabled": True,
        }
        setting = {
            "schema_version": SCHEMA_VERSION,
            "setting_key": "notifications",
            "enabled": True,
            "notifications": {"egress_allowed_hosts": [allowed_host]},
        }
    return HostedWorld(
        cloud=cloud,
        customer=customer,
        domain_id=domain_id,
        agent_id=agent_id,
        version_id=version_id,
        asset_id=asset_id,
        domain=domain,
        agent=agent,
        agent_version=version,
        data_asset=asset,
        policy_create=policy_create,
        capture_policy=capture,
        channel=channel,
        subscription=subscription,
        notifications_setting=setting,
        allowed_host=allowed_host if endpoint_secret_uri else None,
    )


def require_live(environ: Mapping[str, str], base_url: str) -> None:
    """The approval and target guards. Raises before any token or network call."""
    if environ.get("NS_LIVE_APPROVED") != "1":
        raise SeedRefusedError(
            "this script writes to a hosted environment and needs operator approval; "
            "set NS_LIVE_APPROVED=1"
        )
    parts = urlsplit(base_url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise SeedRefusedError("--base-url must be an https origin without credentials")


def _ensure(
    client: Client,
    report: Report,
    item: str,
    get_path: str,
    post_path: str,
    body: Mapping[str, Any],
    *,
    blocked_reason: str | None = None,
    absent: tuple[int, ...] = (404,),
) -> None:
    # ``absent``: the lookup answers that mean "not there (or not visible yet), try the create".
    # Catalog entity reads answer 403, never 404, for a missing id (no existence oracle), so the
    # catalog items pass (403, 404); a real permission gap then shows as a refused create.
    found = client.call("GET", get_path)
    if found.status == 200:
        report.add(item, "exists")
        return
    if found.status not in absent:
        report.add(item, "failed", f"lookup answered {found.status}")
        return
    made = client.call("POST", post_path, body)
    if made.status in (200, 201):
        report.add(item, "created")
    elif made.status == 409 and found.status != 404 and blocked_reason is None:
        report.add(item, "exists")
    elif made.status == 409 and blocked_reason and blocked_reason in json.dumps(made.body):
        report.add(item, "blocked", blocked_reason)
    else:
        report.add(item, "failed", f"create answered {made.status}")


def _ensure_notifications_setting(client: Client, report: Report, world: HostedWorld) -> None:
    item = "setting:notifications"
    path = "/api/v1/admin/system/settings/notifications"
    view = client.call("GET", path)
    if view.status in (404, 422):
        report.add(item, "blocked", "this deployment's settings route does not store the key")
        return
    if view.status != 200:
        report.add(item, "failed", f"lookup answered {view.status}")
        return
    stored = view.body.get("stored_revision") if isinstance(view.body, dict) else None  # pyright: ignore[reportUnknownMemberType]
    if stored is not None:
        # A stored allow-list is someone's configuration: never replaced from here.
        report.add(item, "exists", "confirm its egress hosts include the channel host")
        return
    written = client.call("PUT", path, world.notifications_setting, {"If-Match": ABSENT_ETAG})
    if written.status in (200, 201):
        report.add(item, "created", "restart the api: stored settings apply at start")
    else:
        report.add(item, "failed", f"store answered {written.status}")


def seed_world(world: HostedWorld, client: Client) -> Report:
    """Apply the world through public routes. Order: domain, catalog, policy, setting, channel."""
    report = Report()
    domains = "/api/v1/admin/platform/domains"
    existing = client.call("GET", f"{domains}/{p(world.domain_id)}")
    if existing.status == 200 and isinstance(existing.body, dict):
        if existing.body.get("status") == "retired":  # pyright: ignore[reportUnknownMemberType]
            report.add("domain", "failed", "the domain is retired; it cannot be seeded again")
            return report
        report.add("domain", "exists")
    elif existing.status == 404:
        made = client.call("POST", domains, world.domain)
        report.add(
            "domain",
            "created" if made.status in (200, 201) else "failed",
            "" if made.status in (200, 201) else f"create answered {made.status}",
        )
    else:
        report.add("domain", "failed", f"lookup answered {existing.status}")
    if report.status_of("domain") == "failed":
        return report
    entities = "/api/v1/catalog/entities"
    for item, doc in (
        ("agent", world.agent),
        ("agent_version", world.agent_version),
        ("data_asset", world.data_asset),
    ):
        _ensure(
            client,
            report,
            item,
            f"{entities}/{p(str(doc['id']))}",
            entities,
            doc,
            absent=(403, 404),
        )
    policies = f"/api/v1/governance/policy/domains/{p(world.domain_id)}/policies"
    policy_id = str(world.policy_create["policy_id"])
    _ensure(client, report, "policy", f"{policies}/{policy_id}", policies, world.policy_create)
    if world.channel is None or world.subscription is None:
        report.add("channel", "skipped", "no endpoint reference supplied: scenario step S6 is OPEN")
        report.add("subscription", "skipped", "no channel")
        return report
    _ensure_notifications_setting(client, report, world)
    notifications = "/api/v1/admin/notifications"
    channel_id = str(world.channel["channel_id"])
    _ensure(
        client,
        report,
        "channel",
        f"{notifications}/channels/{channel_id}",
        f"{notifications}/channels",
        world.channel,
        blocked_reason="notifications_not_configured",
    )
    if report.status_of("channel") in ("blocked", "failed"):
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


def resolve_token(token_file: str | None, environ: Mapping[str, str]) -> str:
    """The operator token, by ``make demo-check``'s resolver (token file, else the Azure CLI)."""
    spec = importlib.util.spec_from_file_location(
        "sbx_demo_check_for_north_star_hosted", _SIGNIN_SCRIPT
    )
    if spec is None or spec.loader is None:
        raise SeedRefusedError("scripts/sandbox/sbx_demo_check.py cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    try:
        return str(module.resolve_token(token_file, environ))
    except Exception as exc:  # the resolver's error names the fix and never a token
        raise SeedRefusedError(str(exc)) from None


def add_common_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--base-url", required=True, help="https origin that serves /api/v1")
    parser.add_argument("--customer-id", default=None, help="the deployment's own customer id")
    parser.add_argument("--cloud", choices=tuple(REGIONS), default="commercial")
    parser.add_argument("--region", default=None, help="domain residency region (default by cloud)")
    parser.add_argument("--source-id", default=DEFAULT_SOURCE_ID)
    parser.add_argument("--token-file", default=None, help="file holding the operator token")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Seed the hosted north-star test domain.")
    add_common_arguments(parser)
    parser.add_argument("--allowed-host", default=None, help="bare DNS host of the webhook")
    parser.add_argument("--endpoint-secret-uri", default=None, help="Key Vault secret of the URL")
    parser.add_argument(
        "--hmac-secret-uri", default=None, help="Key Vault secret of the signing key"
    )
    parser.add_argument("--capture-policy-out", type=Path, default=DEFAULT_CAPTURE_POLICY_OUT)
    return parser


def write_capture_policy(path: Path, world: HostedWorld) -> None:
    if world.capture_policy.get("state") != "proposed":  # pragma: no cover - construction guard
        raise AssertionError("the north-star capture policy must stay proposed")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(world.capture_policy, indent=2, sort_keys=True) + "\n", "utf-8")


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
        require_live(env, args.base_url)
        world = build_hosted_world(
            args.cloud,
            args.customer_id or env.get("NS_AUTH_CUSTOMER_ID", ""),
            region=args.region,
            source_id=args.source_id,
            allowed_host=args.allowed_host,
            endpoint_secret_uri=args.endpoint_secret_uri,
            hmac_secret_uri=args.hmac_secret_uri,
        )
        access = (signin or resolve_token)(args.token_file, env)
    except SeedRefusedError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    report = seed_world(world, Client(args.base_url, access, transport))
    write_capture_policy(args.capture_policy_out, world)
    print(report.render())
    print(
        f"capture policy stays proposed; its body is at {args.capture_policy_out}. "
        "Capture turns on only through an approved capture_policy_change."
    )
    if report.status_of("channel") == "skipped":
        print("OPEN: no webhook endpoint reference, so scenario step S6 (notified) will be OPEN.")
    if report.exit_code == EXIT_BLOCKED:
        print("BLOCKED: an operator action is needed; see the rows above.", file=sys.stderr)
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
