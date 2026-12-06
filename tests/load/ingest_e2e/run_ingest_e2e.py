"""Operator CLI for the end-to-end ingest profiles (PRP-84 item 5): pilot-1k, enterprise-10k and
capture-on. Each run drives locust load (isolated subprocess) beside the event-to-graph probe and
writes one ``ingest-e2e/v1`` evidence document with what was MEASURED beside the quoted targets.

The map WebSocket needs the ``websockets`` package, which is not a repo dependency. Run with:

    uv run --with websockets python tests/load/ingest_e2e/run_ingest_e2e.py pilot-1k \\
        --host http://127.0.0.1:8000 --out docs/evidence/G07/ingest

Secrets come from environment variables only, never from flags, and are never written to
evidence or stdout:

    NS_LOAD_CREDENTIALS_JSON      JSON list of load producers (same as run_profile.py)
    NS_E2E_PROBE_PRODUCER_ID      the dedicated probe producer id
    NS_E2E_PROBE_PRODUCER_SECRET  the dedicated probe producer secret
    NS_E2E_READER_TOKEN           bearer token with data.read for the catalog and the WebSocket

A host other than 127.0.0.1, ::1 or localhost is refused unless NS_LIVE_APPROVED=1 is set and
--environment-label names the environment (exit 2). --dry-run prints the plan and makes no
network call. Sampling of replicas, lag and partitions comes from --replicas-cmd, --lag-cmd and
--partitions-cmd (argument lists run without a shell; see ingest_e2e/profiles.py); with none
supplied those series are recorded as not_sampled.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import shlex
import sys
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    # Run as a script, sys.path[0] is this directory, whose profiles.py would shadow the
    # tests/load/profiles package. Drop it and put tests/load first (the run_profile.py pattern).
    # Only as a script: importing this module (pytest) never changes sys.path.
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != _HERE]
    sys.path.insert(0, str(_HERE.parent))

from profiles.definitions import RunPlan, TargetRequiredError, resolve_run  # noqa: E402
from profiles.runner import run_locust  # noqa: E402

from ingest_e2e.capture_runner import run_capture_locust  # noqa: E402
from ingest_e2e.evidence import (  # noqa: E402
    DELTA_NODE_CAP_NOTE,
    build_evidence,
    locust_stage_summary,
    targets_table,
    throughput_and_latency,
    write_evidence,
)
from ingest_e2e.harness import HarnessConfig, run_harness  # noqa: E402
from ingest_e2e.probe import (  # noqa: E402
    HttpxCatalogReader,
    HttpxEventPoster,
    ProbeConfig,
    ProbeTarget,
    WebSocketMapFeed,
)
from ingest_e2e.profiles import (  # noqa: E402
    CAPTURE_CONTENT_SHAPE,
    CAPTURE_COUNTERS,
    INGEST_PROFILES,
    LOAD_DOMAIN,
    MEASURED_STAGE,
    IngestProfile,
    Sampler,
    SamplerSpec,
    capture_counters,
    capture_section,
    default_run_command,
    is_loopback,
)

LIVE_APPROVED_ENV = "NS_LIVE_APPROVED"
ENV_LOAD_CREDENTIALS = "NS_LOAD_CREDENTIALS_JSON"
ENV_PROBE_PRODUCER_ID = "NS_E2E_PROBE_PRODUCER_ID"
ENV_PROBE_PRODUCER_SECRET = "NS_E2E_PROBE_PRODUCER_SECRET"
ENV_READER_TOKEN = "NS_E2E_READER_TOKEN"
TOKEN_ENV_VARS = (
    ENV_LOAD_CREDENTIALS,
    ENV_PROBE_PRODUCER_ID,
    ENV_PROBE_PRODUCER_SECRET,
    ENV_READER_TOKEN,
)
DEFAULT_OUT = "docs/evidence/G07/ingest"
METHOD = (
    "locust headless in ramp stages (isolated uv env) beside the event-to-graph probe "
    "(tests/load/ingest_e2e); synthetic events only; edge latency is per POST (a batch)"
)


def refusals(host: str, environment_label: str | None, env: Mapping[str, str]) -> list[str]:
    """Why a run against ``host`` must not start. Empty for a loopback host."""
    parts = urlsplit(host)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ["--host must be an absolute http(s) URL"]
    if is_loopback(host):
        return []
    out: list[str] = []
    if env.get(LIVE_APPROVED_ENV) != "1":
        out.append(f"a non-loopback host needs {LIVE_APPROVED_ENV}=1 (operator-approved live run)")
    if not environment_label:
        out.append("a non-loopback host needs --environment-label naming the environment")
    return out


def ws_base(host: str) -> str:
    parts = urlsplit(host)
    scheme = "wss" if parts.scheme == "https" else "ws"
    return f"{scheme}://{parts.netloc}{parts.path.rstrip('/')}"


def split_command(value: str, *, posix: bool | None = None) -> tuple[str, ...]:
    """A ``--*-cmd`` value as an argument list.

    A JSON list of strings is taken as given. Anything else is split like a shell would, in
    non-POSIX mode on Windows so backslash paths survive (that mode keeps double quotes on a
    part, which are stripped here).
    """
    text = value.strip()
    if text.startswith("["):
        try:
            raw = json.loads(text)
        except ValueError:
            raw = None
        if isinstance(raw, list) and all(isinstance(part, str) for part in raw):
            return tuple(raw)
    use_posix = os.name != "nt" if posix is None else posix
    parts = shlex.split(text, posix=use_posix)
    if not use_posix:
        parts = [p[1:-1] if len(p) > 1 and p[0] == p[-1] == '"' else p for p in parts]
    return tuple(parts)


def _command(value: str) -> tuple[str, ...]:
    argv = split_command(value)
    if not argv:
        raise argparse.ArgumentTypeError("command must not be empty")
    return argv


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("profile", choices=sorted(INGEST_PROFILES))
    ap.add_argument("--host", required=True, help="target base URL (the ingest edge and the API)")
    ap.add_argument("--environment-label", help="name of the environment (required off loopback)")
    ap.add_argument("--out", default=DEFAULT_OUT, help="evidence directory")
    ap.add_argument("--duration", type=int, help="seconds (default: the base profile's)")
    ap.add_argument("--users", type=int, help="locust users at full rate (default: the profile's)")
    ap.add_argument("--probe-rate", type=float, help="probes per second (default 0.5)")
    ap.add_argument("--replicas-cmd", type=_command, help="prints replica counts as JSON")
    ap.add_argument("--lag-cmd", type=_command, help="prints consumer lag as JSON")
    ap.add_argument("--partitions-cmd", type=_command, help="prints the partition count")
    ap.add_argument("--sample-interval", type=float, default=10.0, help="seconds between samples")
    ap.add_argument("--capture-setup-cmd", type=_command, help="capture-on: enables the policy")
    ap.add_argument("--capture-stats-cmd", type=_command, help="capture-on: prints counters JSON")
    ap.add_argument("--probe-cloud", default="commercial")
    ap.add_argument("--probe-customer", default="synthco")
    ap.add_argument("--probe-source", default="dev-source")
    ap.add_argument("--probe-domain", default=LOAD_DOMAIN)
    ap.add_argument("--dry-run", action="store_true", help="print the plan only; no network call")
    return ap


def _executable(cmd: Sequence[str] | None) -> str:
    return cmd[0] if cmd else "not supplied"


def _stage_plans(
    profile: IngestProfile, base_plan: RunPlan, host: str, label: str | None
) -> list[tuple[Any, RunPlan]]:
    out: list[tuple[Any, RunPlan]] = []
    for stage in profile.stages(base_plan.duration_seconds, base_plan.users):
        plan = resolve_run(
            profile.base_name,
            host=host,
            duration_seconds=stage.duration_seconds,
            users=stage.users,
            skew_multiple=base_plan.skew_multiple,
            environment_label=label,
        )
        out.append((stage, plan))
    return out


def build_plan(
    args: argparse.Namespace, profile: IngestProfile, env: Mapping[str, str]
) -> dict[str, Any]:
    """The run plan as data (printed by --dry-run). No secret and no network."""
    base_plan = resolve_run(
        profile.base_name,
        host=args.host,
        duration_seconds=args.duration,
        users=args.users,
        environment_label=args.environment_label,
    )
    rate = args.probe_rate or profile.probe_rate_per_second
    plan: dict[str, Any] = {
        "profile": profile.name,
        "base_profile": profile.base_name,
        "target_events_per_second": profile.target_events_per_second,
        "agents": profile.base.agents,
        "target_host_name": urlsplit(args.host).hostname,
        "loopback": is_loopback(args.host),
        "environment_label": base_plan.environment_label,
        "duration_seconds": base_plan.duration_seconds,
        "users": base_plan.users,
        "stages": [
            {"label": s.label, "users": s.users, "duration_seconds": s.duration_seconds}
            for s, _ in _stage_plans(profile, base_plan, args.host, args.environment_label)
        ],
        "measured_stage": MEASURED_STAGE,
        "probe_rate_per_second": rate,
        "probes": max(1, round(base_plan.duration_seconds * rate)),
        "sampling": {
            "replicas_cmd": _executable(args.replicas_cmd),
            "lag_cmd": _executable(args.lag_cmd),
            "partitions_cmd": _executable(args.partitions_cmd),
            "interval_seconds": args.sample_interval,
        },
        "token_env_vars": list(TOKEN_ENV_VARS),
        "evidence_dir": args.out,
        "would_refuse": refusals(args.host, args.environment_label, env),
        "real_azure_status": profile.real_azure_status if profile.capture_on else "OPEN (PRP-66)",
        "network_calls_made": 0,
    }
    if profile.capture_on:
        plan["capture"] = {
            "policy_domain": profile.capture_domain,
            "setup_cmd": _executable(args.capture_setup_cmd),
            "stats_cmd": _executable(args.capture_stats_cmd),
            "load_scenario": "content-bearing CloudEvents (locustfile_capture.py)",
            "content_shape": CAPTURE_CONTENT_SHAPE,
        }
    return plan


def assemble_sections(
    *,
    profile: IngestProfile,
    plan: RunPlan,
    stages: list[dict[str, Any]],
    observation_points: dict[str, dict[str, Any]],
    feed_connected: bool,
    feed_failure: str | None,
    sampler: Sampler,
    host: str,
    capture: dict[str, Any] | None,
    probe_rate: float,
) -> dict[str, Any]:
    """The item-5 evidence sections (everything beyond the probe's own points)."""
    throughput, edge_latency = throughput_and_latency(stages, MEASURED_STAGE)
    achieved = throughput.get("achieved_events_per_second")
    notes = [
        DELTA_NODE_CAP_NOTE,
        "e2e probes ran across every ramp stage, not only the measured full-rate stage; "
        "throughput and edge latency are from the full-rate stage only (locust percentiles "
        "cannot be merged across stages).",
        "targets are planning targets, measured not guaranteed; meets_target is data and no "
        "threshold was tuned to a result. G07 stays OPEN until an approved real-Azure run.",
    ]
    if is_loopback(host):
        notes.append(
            "loopback target: the client, the API and the emulators share one host, so numbers "
            "are emulator and shared-host results, not product capacity."
        )
    sections: dict[str, Any] = {
        "profile": {
            "name": profile.name,
            "base_profile": profile.base_name,
            "target_events_per_second": profile.target_events_per_second,
            "duration_seconds": plan.duration_seconds,
            "users": plan.users,
            "ramp_stages": [
                {
                    "label": s["label"],
                    "users": s["users"],
                    "duration_seconds_requested": s["duration_seconds_requested"],
                }
                for s in stages
            ],
            "probe_rate_per_second": probe_rate,
            "capture_on": profile.capture_on,
            "real_azure_status": profile.real_azure_status,
        },
        "throughput": throughput,
        "edge_latency_ms": edge_latency,
        "scaling": {
            "replicas": sampler.replicas_doc(),
            "partition_count": sampler.partitions_doc(host=host),
            "consumer_lag": sampler.lag_doc(),
        },
        "measured_vs_target": targets_table(
            target_events_per_second=profile.target_events_per_second,
            achieved_events_per_second=achieved,
            observation_points=observation_points,
        ),
        "probe_feed": {"connected": feed_connected, "failure": feed_failure},
        "notes": notes,
    }
    if capture is not None:
        sections["capture"] = capture
    return sections


def run_stages(
    stage_plans: list[tuple[Any, RunPlan]],
    *,
    credentials_json: str,
    evidence_dir: Path,
    run_id: str,
    capture_content: bool = False,
) -> list[dict[str, Any]]:
    """Run the ramp stages one after the other (blocking; used as the harness background load).

    ``capture_content`` runs the content-bearing locustfile (capture-on) instead of the base one.
    """
    out: list[dict[str, Any]] = []
    for stage, plan in stage_plans:
        locust_run = run_capture_locust if capture_content else run_locust
        code, path, _tail = locust_run(
            plan,
            credentials_json=credentials_json,
            evidence_dir=evidence_dir,
            method=METHOD,
            run_id=run_id,
            suffix=f"-e2e-{stage.label}",
        )
        doc = json.loads(path.read_text(encoding="utf-8")) if path is not None else None
        out.append(
            {
                "label": stage.label,
                "users": stage.users,
                "duration_seconds_requested": stage.duration_seconds,
                "locust_exit_code": code,
                **locust_stage_summary(doc),
            }
        )
    return out


def _counters_or_none(cmd: Sequence[str] | None) -> dict[str, int] | None:
    if cmd is None:
        return None
    try:
        return capture_counters(default_run_command(cmd))
    except Exception:
        return None


async def _execute(
    args: argparse.Namespace, profile: IngestProfile, env: Mapping[str, str]
) -> tuple[Path, int]:
    label = args.environment_label
    base_plan = resolve_run(
        profile.base_name,
        host=args.host,
        duration_seconds=args.duration,
        users=args.users,
        environment_label=label,
    )
    stage_plans = _stage_plans(profile, base_plan, args.host, label)
    rate = args.probe_rate or profile.probe_rate_per_second
    run_id = uuid.uuid4().hex[:8]
    out_dir = Path(args.out)

    sampler = Sampler(
        SamplerSpec(
            replicas_cmd=args.replicas_cmd,
            lag_cmd=args.lag_cmd,
            partitions_cmd=args.partitions_cmd,
            interval_seconds=args.sample_interval,
        )
    )
    policy_setup = "not applicable"
    before: dict[str, int] | None = None
    if profile.capture_on:
        if args.capture_setup_cmd is None:
            policy_setup = "not confirmed (no --capture-setup-cmd supplied)"
        else:
            try:
                await asyncio.to_thread(default_run_command, args.capture_setup_cmd)
                policy_setup = f"operator command succeeded: {args.capture_setup_cmd[0]}"
            except Exception as exc:
                policy_setup = f"operator command failed: {type(exc).__name__}"
        before = await asyncio.to_thread(_counters_or_none, args.capture_stats_cmd)

    target = ProbeTarget(
        cloud=args.probe_cloud,
        customer_id=args.probe_customer,
        source_id=args.probe_source,
        domain_id=args.probe_domain,
        producer_id=env[ENV_PROBE_PRODUCER_ID],
    )
    authorization = f"Bearer {env[ENV_PROBE_PRODUCER_ID]}.{env[ENV_PROBE_PRODUCER_SECRET]}"
    poster = HttpxEventPoster(base_url=args.host, authorization=authorization)
    catalog = HttpxCatalogReader(base_url=args.host, bearer_token=env[ENV_READER_TOKEN])
    config = HarnessConfig(
        probes=max(1, round(base_plan.duration_seconds * rate)),
        rate_per_second=rate,
        run_id=run_id,
        environment_label=base_plan.environment_label,
        capture_on=profile.capture_on,
        probe=ProbeConfig(),
    )
    credentials = env[ENV_LOAD_CREDENTIALS]
    stages: list[dict[str, Any]] = []

    def background() -> list[dict[str, Any]]:
        stages.extend(
            run_stages(
                stage_plans,
                credentials_json=credentials,
                evidence_dir=out_dir / "locust",
                run_id=run_id,
                capture_content=profile.capture_on,
            )
        )
        return stages

    stop = asyncio.Event()
    sampling = asyncio.create_task(sampler.run(stop))
    try:
        async with WebSocketMapFeed(
            ws_base(args.host), env[ENV_READER_TOKEN], args.probe_domain
        ) as feed:
            result = await run_harness(
                config, target, poster=poster, catalog=catalog, feed=feed, background=background
            )
            feed_failure = feed.failure
    finally:
        stop.set()
        await sampling

    capture: dict[str, Any] | None = None
    if profile.capture_on:
        after = await asyncio.to_thread(_counters_or_none, args.capture_stats_cmd)
        measured = next((s for s in stages if s["label"] == MEASURED_STAGE), {})
        capture = capture_section(
            profile,
            before=before,
            after=after,
            policy_setup=policy_setup,
            events_accepted=measured.get("events_accepted"),
            requests_429=measured.get("requests_429"),
        )

    common: dict[str, Any] = {
        "environment_label": base_plan.environment_label,
        "rate_per_second": rate,
        "timeout_seconds": config.probe.timeout_seconds,
        "started_at": result.started_at,
        "finished_at": result.finished_at,
        "capture_on": profile.capture_on,
    }
    first = build_evidence(result.samples, **common)
    sections = assemble_sections(
        profile=profile,
        plan=base_plan,
        stages=stages,
        observation_points=first["observation_points"],
        feed_connected=feed_failure is None,
        feed_failure=feed_failure,
        sampler=sampler,
        host=args.host,
        capture=capture,
        probe_rate=rate,
    )
    doc = build_evidence(result.samples, sections=sections, **common)
    path = write_evidence(out_dir, doc, suffix=f"-{profile.name}")
    measured_ok = doc["throughput"]["status"] == "measured"
    return path, 0 if measured_ok else 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    profile = INGEST_PROFILES[args.profile]
    env = os.environ

    try:
        plan = build_plan(args, profile, env)
    except (TargetRequiredError, ValueError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    if args.dry_run:
        print(json.dumps(plan, indent=2))
        return 0

    reasons = refusals(args.host, args.environment_label, env)
    if reasons:
        for reason in reasons:
            print(f"refused: {reason}", file=sys.stderr)
        return 2
    missing = [name for name in TOKEN_ENV_VARS if not env.get(name)]
    if missing:
        print("missing environment variables: " + ", ".join(missing), file=sys.stderr)
        return 2
    if importlib.util.find_spec("websockets") is None:
        print(
            "the 'websockets' package is required for the map probe; run with "
            "`uv run --with websockets python tests/load/ingest_e2e/run_ingest_e2e.py ...`",
            file=sys.stderr,
        )
        return 2

    path, code = asyncio.run(_execute(args, profile, env))
    print(f"evidence: {path}")
    return code


__all__ = ["CAPTURE_COUNTERS", "main", "refusals"]

if __name__ == "__main__":
    raise SystemExit(main())
