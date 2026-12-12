"""Remove what ``north_star_seed.py`` created in ``north-star-acceptance`` (PRP-109 item 5).

    NS_LIVE_APPROVED=1 NS_ENTRA_TENANT_ID=<guid> NS_ENTRA_CLIENT_ID=<guid> \
      uv run python scripts/gates/north_star_teardown.py --base-url <frontend or API origin> \
      --customer-id <the deployment's own customer id>

Public routes only, same guards as the seed (``NS_LIVE_APPROVED=1``, the deployment's own customer
id and never ``synthco``, https, a signed-in operator token that is never printed). Every id it
touches is derived from the dedicated domain, so nothing outside ``north-star-acceptance`` can be
named. Order: subscription, channel (both deleted), the test agent version, agent and data asset
(deprecated: the catalog offers no delete), the domain (retired: it keeps its id for audit).

What it cannot remove it LISTS, and never purges silently:

* the draft policy (the policy routes have no delete; retiring it is an approved action);
* action intents, including every ``capture_policy_change`` proposal (an intent is an immutable
  action record; none can be withdrawn through the API);
* audit records (an append-only chain);
* captured interactions, which stay until their capture policy's retention expires; the count is
  reported (``synthetic-demo`` class, 7 days).

Idempotent: an object already gone is reported ``absent``; a rerun after a partial run finishes it.
Exit 0 = nothing left to remove (kept objects are listed), 1 = bad arguments, 2 = refused,
3 = a step failed.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

sys.path.insert(0, str(Path(__file__).resolve().parent))

import north_star_seed as seed

__all__ = ["main", "teardown_world"]

_DEPRECATED: Final = "deprecated"


def _items(response: seed.ApiResponse) -> list[dict[str, Any]]:
    body = response.body
    items = body.get("items") if isinstance(body, dict) else None  # pyright: ignore[reportUnknownMemberType]
    if not isinstance(items, list):
        return []
    return [i for i in items if isinstance(i, dict)]  # pyright: ignore[reportUnknownVariableType]


def _delete(client: seed.Client, report: seed.Report, item: str, path: str) -> None:
    found = client.call("GET", path)
    if found.status == 404:
        report.add(item, "absent")
        return
    if found.status != 200:
        report.add(item, "failed", f"lookup answered {found.status}")
        return
    etag = seed.etag_of(found)
    done = client.call("DELETE", path, None, {"If-Match": etag} if etag else None)
    if done.status in (200, 202, 204):
        report.add(item, "removed")
    elif done.status == 404:
        report.add(item, "absent")
    else:
        report.add(item, "failed", f"delete answered {done.status}")


def _deprecate(client: seed.Client, report: seed.Report, item: str, entity_id: str) -> None:
    path = f"/api/v1/catalog/entities/{seed.p(entity_id)}"
    found = client.call("GET", path)
    if found.status == 404:
        report.add(item, "absent")
        return
    if found.status == 403:
        # Catalog entity reads answer 403, never 404, for a missing id (no existence oracle).
        report.add(item, "absent", "lookup answered 403: missing, or not visible to this caller")
        return
    if found.status != 200:
        report.add(item, "failed", f"lookup answered {found.status}")
        return
    body: Any = found.body
    if isinstance(body, dict) and body.get("lifecycle_status") == _DEPRECATED:  # pyright: ignore[reportUnknownMemberType]
        report.add(item, "retired", "already deprecated")
        return
    etag = seed.etag_of(found)
    if not etag:
        report.add(item, "failed", "the lookup carried no ETag")
        return
    done = client.call("POST", f"{path}/deprecate", None, {"If-Match": etag})
    if done.status in (200, 201):
        report.add(item, "retired", "deprecated (the catalog has no delete)")
    else:
        report.add(item, "failed", f"deprecate answered {done.status}")


def _retire_domain(client: seed.Client, report: seed.Report, domain_id: str) -> None:
    path = f"/api/v1/admin/platform/domains/{seed.p(domain_id)}"
    found = client.call("GET", path)
    if found.status == 404:
        report.add("domain", "absent")
        return
    if found.status != 200:
        report.add("domain", "failed", f"lookup answered {found.status}")
        return
    body: Any = found.body
    if isinstance(body, dict) and body.get("status") == "retired":  # pyright: ignore[reportUnknownMemberType]
        report.add("domain", "retired", "already retired")
        return
    etag = seed.etag_of(found)
    if not etag:
        report.add("domain", "failed", "the lookup carried no ETag")
        return
    done = client.call("POST", f"{path}/retire", None, {"If-Match": etag})
    if done.status in (200, 201):
        report.add("domain", "retired", "keeps its id for audit; accepts no new data")
    else:
        report.add("domain", "failed", f"retire answered {done.status}")


def _kept(client: seed.Client, report: seed.Report, world: seed.HostedWorld) -> None:
    """List what cannot be removed through the API. Reads only."""
    policy = client.call(
        "GET",
        f"/api/v1/governance/policy/domains/{seed.p(world.domain_id)}/policies/{seed.POLICY_ID}",
    )
    if policy.status == 200:
        report.add(
            "policy",
            "kept",
            f"{seed.POLICY_ID}: no delete route; retire it through an approved policy action",
        )
    elif policy.status == 404:
        report.add("policy", "absent")
    else:
        report.add("policy", "failed", f"lookup answered {policy.status}")

    intents = client.call("GET", f"/api/v1/actions/domains/{seed.p(world.domain_id)}/intents")
    if intents.status == 200:
        rows = _items(intents)
        kinds: dict[str, int] = {}
        for row in rows:
            intent = row.get("intent")
            kind = str(intent.get("action_kind")) if isinstance(intent, dict) else "unknown"  # pyright: ignore[reportUnknownMemberType]
            kinds[kind] = kinds.get(kind, 0) + 1
        proposals = kinds.get("capture_policy_change", 0)
        listing = ", ".join(f"{k}={v}" for k, v in sorted(kinds.items())) or "none"
        report.add(
            "action-intents",
            "kept" if rows else "absent",
            f"immutable action records ({listing}); capture_policy_change proposals: {proposals}",
        )
    elif intents.status in (403, 404):
        report.add("action-intents", "unknown", f"the list answered {intents.status}")
    else:
        report.add("action-intents", "failed", f"list answered {intents.status}")

    captured = client.call(
        "GET", f"/api/v1/domains/{seed.p(world.domain_id)}/interactions?limit=100"
    )
    if captured.status == 200:
        count = len(_items(captured))
        more = isinstance(captured.body, dict) and bool(captured.body.get("next_cursor"))  # pyright: ignore[reportUnknownMemberType]
        report.add(
            "interactions",
            "kept" if count else "absent",
            f"{count}{'+' if more else ''} captured; kept until retention expires, not purged here",
        )
    elif captured.status in (403, 404):
        report.add("interactions", "unknown", f"the list answered {captured.status}")
    else:
        report.add("interactions", "failed", f"list answered {captured.status}")
    report.add("audit", "kept", "append-only chain; audit records are never removed")


def teardown_world(world: seed.HostedWorld, client: seed.Client) -> seed.Report:
    report = seed.Report()
    notifications = "/api/v1/admin/notifications"
    _delete(client, report, "subscription", f"{notifications}/subscriptions/{seed.SUBSCRIPTION_ID}")
    _delete(client, report, "channel", f"{notifications}/channels/{seed.CHANNEL_ID}")
    _deprecate(client, report, "agent_version", world.version_id)
    _deprecate(client, report, "agent", world.agent_id)
    _deprecate(client, report, "data_asset", world.asset_id)
    _kept(client, report, world)
    if report.count("failed"):
        report.add("domain", "failed", "not retired: fix the failures above and rerun")
    else:
        _retire_domain(client, report, world.domain_id)
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Remove the hosted north-star test domain objects."
    )
    seed.add_common_arguments(parser)
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    transport: seed.Transport = seed.urllib_transport,
    signin: Callable[[str | None, Mapping[str, str]], str] | None = None,
) -> int:
    env = os.environ if environ is None else environ
    try:
        args = build_parser().parse_args(argv)
    except SystemExit:
        return seed.EXIT_USAGE
    try:
        seed.require_live(env, args.base_url)
        world = seed.build_hosted_world(
            args.cloud,
            args.customer_id or env.get("NS_AUTH_CUSTOMER_ID", ""),
            region=args.region,
            source_id=args.source_id,
            detector_set_version="unused",
        )
        access = (signin or seed.resolve_token)(args.token_file, env)
    except seed.SeedRefusedError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return seed.EXIT_REFUSED
    report = teardown_world(world, seed.Client(args.base_url, access, transport))
    print(report.render())
    kept = [item for item, status, _ in report.rows if status == "kept"]
    if kept:
        print(f"NOT REMOVED (listed, never purged silently): {', '.join(kept)}")
    return seed.EXIT_FAILED if report.count("failed") else seed.EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
