"""Operator-gated live groundedness run: preconditions and evidence writer (PRP-80 item 6).

The live run replays the SAME 100 questions on the SAME seeded world through the SAME engine, tools
and judge as the offline run. Only the scripted model is replaced by the configured
``approved_endpoint`` adapter, built through the builder's own public gating (``resolve_adapters``,
``create_adapter``) with a managed-identity / Entra credential. No key is ever read.

This module holds everything that can be tested without a model: the refusal logic
(``refusal_reason``), the evidence writer (``write_evidence``) and the pass-rate arithmetic. The
paid part (``run_live``) is only called by the ``live``-marked test.

The run records the pass rate against the >90 % target; it does not assert it (PRP-80
clarification 6). Wording never claims anything is compliant or verified.
"""

from __future__ import annotations

import json
import math
import time
from collections import Counter
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Final, cast

from groundedness_harness import TranscriptAdapter, observe, principal
from groundedness_judge import Expected, judge_turn
from groundedness_runner import CATEGORIES, load_questions, load_transcript
from groundedness_world import NOW, build_world
from neurosphere_api.copilot import CopilotEngine, CopilotSettings
from neurosphere_api.runtime.builders.copilot import (
    CopilotCredentialConfigError,
    CopilotRuntimeSettings,
    refuse_credential_shaped_env,
)
from neurosphere_core.cloud.profile import CloudName, profile_for
from neurosphere_core.copilot.models import (
    ModelAdapter,
    ModelEvent,
    ModelRequest,
    TextDelta,
    create_adapter,
    resolve_adapters,
)
from neurosphere_core.copilot.models.endpoints import require_endpoint
from neurosphere_core.copilot.models.protocol import AdapterDescriptor
from neurosphere_core.errors import CapabilityUnavailableError
from pydantic import ValidationError

__all__ = [
    "TARGET_PERCENT",
    "LiveMeta",
    "LiveResult",
    "pass_rate",
    "refusal_reason",
    "render_readme",
    "run_live",
    "write_evidence",
]

TARGET_PERCENT: Final = 90.0
APPROVAL_ENV: Final = "NS_LIVE_APPROVED"
HERE = Path(__file__).resolve().parent
EVIDENCE_ROOT: Final = HERE.parents[2] / "docs" / "evidence" / "copilot-groundedness"
_FIELDS: Final = (
    ("mode", "NS_COPILOT_MODE"),
    ("endpoint", "NS_COPILOT_ENDPOINT"),
    ("deployment", "NS_COPILOT_DEPLOYMENT"),
    ("api_version", "NS_COPILOT_API_VERSION"),
    ("region", "NS_COPILOT_REGION"),
    ("model_feature", "NS_COPILOT_MODEL_FEATURE"),
    ("sku", "NS_COPILOT_SKU"),
    ("oauth_scope", "NS_COPILOT_OAUTH_SCOPE"),
)


def _settings(environ: Mapping[str, str]) -> CopilotRuntimeSettings:
    values: dict[str, Any] = {
        name: environ[var] for name, var in _FIELDS if environ.get(var, "").strip()
    }
    return CopilotRuntimeSettings(**values)


def _cloud(environ: Mapping[str, str]) -> CloudName:
    return CloudName(environ.get("NS_CLOUD", "").strip() or "commercial")


def refusal_reason(environ: Mapping[str, str]) -> str | None:
    """Why the live run must not start (an ``OPEN: ...`` message), or ``None`` to go ahead.

    Checks, in order: operator approval, a credential-free ``approved_endpoint`` configuration
    with endpoint and deployment, then the capability-matrix gating that decides whether the
    adapter is enabled for the cloud, region and model feature. Pure: no network, no credential.
    """
    if environ.get(APPROVAL_ENV) != "1":
        return "OPEN: live run not approved (set NS_LIVE_APPROVED=1 with operator approval)"
    try:
        refuse_credential_shaped_env(environ)
        settings = _settings(environ)
    except CopilotCredentialConfigError as exc:
        return f"OPEN: {exc}"
    except (ValidationError, ValueError):
        return "OPEN: the NS_COPILOT_* or NS_CLOUD values are not valid"
    if settings.mode != "approved_endpoint":
        return "OPEN: live run needs NS_COPILOT_MODE=approved_endpoint"
    missing = [
        var
        for name, var in _FIELDS
        if name in ("endpoint", "deployment", "region", "model_feature")
        and not getattr(settings, name)
    ]
    if missing:
        return f"OPEN: live run needs {', '.join(missing)}"
    cloud = _cloud(environ).value
    try:
        config = settings.adapter_config()
        require_endpoint(cloud, config.endpoint)
    except CapabilityUnavailableError as exc:
        return f"OPEN: the endpoint is refused ({exc.reason})"
    except Exception:  # any config failure is a refusal, never a crash
        return "OPEN: the NS_COPILOT_* configuration is incomplete or invalid"
    entries = resolve_adapters(cloud=cloud, region=settings.region or "", configs=[config])
    entry = next(e for e in entries if e.kind == "approved_endpoint")
    if not entry.enabled:
        return f"OPEN: the adapter is not enabled for this cloud and region ({entry.reason_code})"
    return None


def build_adapter(environ: Mapping[str, str], credential: Any) -> ModelAdapter:
    """The configured adapter through the capability gating; call only after ``refusal_reason``."""
    settings = _settings(environ)
    config = settings.adapter_config()
    cloud = _cloud(environ).value
    entries = resolve_adapters(cloud=cloud, region=settings.region or "", configs=[config])
    entry = next(e for e in entries if e.kind == "approved_endpoint")
    return create_adapter(entry, cloud=cloud, credential=credential)


def credential_for(environ: Mapping[str, str]) -> Any:
    """Entra credential: the developer chain only when ``NS_ENV`` is local (as the API builder)."""
    from azure.identity.aio import DefaultAzureCredential

    profile = profile_for(_cloud(environ))
    return DefaultAzureCredential(
        authority=profile.login_host,
        exclude_environment_credential=environ.get("NS_ENV", "local") != "local",
    )


# -- results ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LiveResult:
    """One question's live outcome."""

    id: str
    category: str
    expected: Expected
    outcome: str
    reason: str | None
    passed: bool
    failures: tuple[str, ...]
    first_token_ms: float | None = None


@dataclass(frozen=True, slots=True)
class LiveMeta:
    """What the evidence says about the run. Never holds the endpoint URL or any token."""

    deployment: str
    region: str
    api_version: str | None
    adapter_kind: str
    run_date: date
    model_feature: str | None = None


def pass_rate(results: Sequence[LiveResult]) -> float:
    return 100.0 * sum(r.passed for r in results) / len(results) if results else 0.0


def _per_category(results: Sequence[LiveResult]) -> dict[str, dict[str, Any]]:
    total = Counter(r.category for r in results)
    passed = Counter(r.category for r in results if r.passed)
    order = [c for c in CATEGORIES if c in total] + sorted(set(total) - set(CATEGORIES))
    return {
        c: {"passed": passed[c], "total": total[c], "rate": round(100.0 * passed[c] / total[c], 1)}
        for c in order
    }


def _latency(results: Sequence[LiveResult]) -> dict[str, Any] | None:
    values = sorted(r.first_token_ms for r in results if r.first_token_ms is not None)
    if not values:
        return None
    p95 = values[min(len(values) - 1, math.ceil(0.95 * len(values)) - 1)]
    return {
        "samples": len(values),
        "median_ms": round(values[len(values) // 2], 1),
        "p95_ms": round(p95, 1),
        "max_ms": round(values[-1], 1),
    }


def render_readme(results: Sequence[LiveResult], meta: LiveMeta) -> str:
    """The human summary: pass rate against the target, per-category table, failures."""
    rate = pass_rate(results)
    ok = sum(r.passed for r in results)
    side = "at or above" if rate > TARGET_PERCENT else "not above"
    lines = [
        f"# Copilot groundedness live run, {meta.run_date.isoformat()}",
        "",
        "Operator-run measurement of a real model against the 100-question set. It reports the",
        "pass rate against the judge's structural checks (citation markers, provenance of cited",
        "records, required records, abstention and denial codes). It does not decide whether a",
        "cited record supports every detail of a claim, and it is not an authorization statement.",
        "",
        f"- Date: {meta.run_date.isoformat()}",
        f"- Adapter: {meta.adapter_kind}",
        f"- Deployment: {meta.deployment}",
        f"- Region: {meta.region}",
        f"- API version: {meta.api_version or 'default'}",
        f"- Questions: {len(results)}",
        f"- Pass rate: {ok}/{len(results)} ({rate:.1f}%), {side} the >{TARGET_PERCENT:.0f}% target",
        "",
        "## Per category",
        "",
        "| Category | Passed | Total | Rate |",
        "|---|---|---|---|",
    ]
    for category, row in _per_category(results).items():
        lines.append(f"| {category} | {row['passed']} | {row['total']} | {row['rate']:.1f}% |")
    latency = _latency(results)
    if latency:
        lines += [
            "",
            "## First-token latency",
            "",
            f"Median {latency['median_ms']} ms, p95 {latency['p95_ms']} ms, max "
            f"{latency['max_ms']} ms over {latency['samples']} turns.",
        ]
    failed = [r for r in results if not r.passed]
    lines += ["", "## Failures", ""]
    if not failed:
        lines.append("None.")
    for r in failed:
        lines.append(f"- {r.id} ({r.category}): ended {r.outcome}; " + "; ".join(r.failures))
    lines.append("")
    return "\n".join(lines)


def write_evidence(
    results: Sequence[LiveResult], meta: LiveMeta, evidence_root: Path = EVIDENCE_ROOT
) -> Path:
    """Write ``<root>/<date>/results.json`` and ``README.md``; return the dated folder."""
    folder = evidence_root / meta.run_date.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    rate = pass_rate(results)
    payload: dict[str, Any] = {
        "date": meta.run_date.isoformat(),
        "adapter_kind": meta.adapter_kind,
        "model_deployment": meta.deployment,
        "model_feature": meta.model_feature,
        "region": meta.region,
        "api_version": meta.api_version,
        "target_percent": TARGET_PERCENT,
        "questions": len(results),
        "passed": sum(r.passed for r in results),
        "pass_rate_percent": round(rate, 1),
        "per_category": _per_category(results),
        "first_token_latency": _latency(results),
        "results": [
            {
                "id": r.id,
                "category": r.category,
                "expected": {
                    "outcome": r.expected.outcome,
                    "reason": r.expected.reason,
                    "cite_record_ids": list(r.expected.cite_record_ids),
                },
                "outcome": r.outcome,
                "reason": r.reason,
                "passed": r.passed,
                "failures": list(r.failures),
            }
            for r in results
        ],
    }
    (folder / "results.json").write_text(
        json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8"
    )
    (folder / "README.md").write_text(render_readme(results, meta), encoding="utf-8")
    return folder


# -- the paid run ----------------------------------------------------------------------------------


@dataclass
class _TimingAdapter:
    """Wraps the real adapter: records every request and the first-token latency per turn."""

    inner: ModelAdapter
    recorder: TranscriptAdapter
    first_token_s: float | None = None
    started: float | None = None

    @property
    def descriptor(self) -> AdapterDescriptor:
        return self.inner.descriptor

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        self.recorder.requests.append(request)
        if self.started is None:
            self.started = time.perf_counter()
        async for event in self.inner.stream(request):
            if isinstance(event, TextDelta) and self.first_token_s is None:
                self.first_token_s = time.perf_counter() - self.started
            yield event


async def run_live(environ: Mapping[str, str], run_date: date) -> tuple[list[LiveResult], LiveMeta]:
    """Every question through the real engine with the real adapter, judged. Paid; operator only."""
    from copilot_api_harness import run_turn  # pyright: ignore[reportMissingImports]

    settings = _settings(environ)
    credential = credential_for(environ)
    real = build_adapter(environ, credential)
    try:
        world = await build_world()
        results: list[LiveResult] = []
        for question in load_questions():
            transcript = load_transcript(question)
            timing = _TimingAdapter(real, TranscriptAdapter(rounds=(), answer=""))
            engine = CopilotEngine(
                adapter=cast(ModelAdapter, timing),
                ports=world.ports,
                settings=CopilotSettings(),
                clock=lambda: NOW,
                extra_ports=world.extra,
            )
            turn = await run_turn(
                engine, principal(str(transcript["principal"])), question.question
            )
            observation = observe(turn, timing.recorder.seen())
            verdict = judge_turn(observation, question.expected, world.entity_names)
            results.append(
                LiveResult(
                    id=question.id,
                    category=question.category,
                    expected=question.expected,
                    outcome=observation.status,
                    reason=observation.reason,
                    passed=verdict.passed,
                    failures=verdict.reasons,
                    first_token_ms=(
                        None if timing.first_token_s is None else timing.first_token_s * 1000.0
                    ),
                )
            )
    finally:
        await credential.close()
    meta = LiveMeta(
        deployment=settings.deployment or "",
        region=settings.region or "",
        api_version=settings.api_version,
        adapter_kind=real.descriptor.kind,
        run_date=run_date,
        model_feature=settings.model_feature,
    )
    return results, meta
