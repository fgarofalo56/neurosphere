"""Ingest-edge capture adapter (PRP-103 item 3).

:class:`EdgeCapture` is what :meth:`IngestService.attach_capture` takes: the capture matcher
(PRP-103 item 1), the capture pipeline (item 2) and the audit writer for the domain chain. The
ingest service calls it only on the OTLP traces and CloudEvents telemetry paths, and only while
:attr:`EdgeCapture.active` is true (some policy can match); otherwise the edge is unchanged.

Per request the service (1) extracts body parts from the parsed document BEFORE
``drop_body_fields`` (:meth:`EdgeCapture.collect`, at most ``max_items_per_request`` items with
content; the rest are counted, never captured), (2) maps and validates each item as today, (3) asks
the matcher per item, keyed on the stamped registered source and the payload ``domain_id`` (no
domain, no capture: GD-46), and (4) runs the bounded pipeline, which returns the ``payload_ref``
the service puts on the mapped ``TelemetryEvent`` (copy with update) before the hub message is
built. A shed or failure never fails the telemetry item: the event is published without a
``payload_ref`` (shed) or with ``redaction_state: redaction_failed`` (failure).

PRP-111 adds two inputs to the same pipeline: the tool attributes of an OTLP span
(:meth:`EdgeCapture.collect` with ``spans=True``) and an explicit content push
(:meth:`EdgeCapture.capture_content`), plus the question a producer may ask before sending
(:meth:`EdgeCapture.policy_for`). ``capture_source`` is always the edge's own knowledge.

Content from a source registered as a gateway is never captured in Government, whatever route it
takes and whatever the policy says (:func:`source_unverified`).

Captured values are secret-grade. Nothing here logs, raises with, labels a metric with, or
audits a value: only ids, reason codes and counts leave this module.
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from collections import Counter
from collections.abc import Awaitable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, Protocol

from neurosphere_contracts.actions.v1.actor import Actor
from neurosphere_contracts.telemetry.v1.telemetry_event import TelemetryEvent
from neurosphere_core.audit import AuditDraft, make_subject, sha256_digest
from neurosphere_core.audit.builders import AuditContext, build_after
from neurosphere_core.audit.chains import domain_audit_chain_id
from neurosphere_core.interactions import (
    AUDIT_OP_CAPTURE,
    CAPTURE_SOURCE_EDGE_PUSH,
    CAPTURE_SOURCE_GATEWAY_LOG,
    CAPTURE_SOURCE_OTLP_ATTRIBUTES,
    CaptureAuditEvent,
    CaptureAuditWriter,
    CaptureDecision,
    CaptureEvent,
    CaptureMatcher,
    CaptureOffReason,
    CapturePipeline,
    CapturePolicy,
    CaptureSource,
    CaptureTarget,
    ExtractedBody,
    extract_body_parts,
    interaction_pointer,
)
from neurosphere_core.payload.guard import find_body_fields, is_body_field

from neurosphere_api.ingest import otlp_mapping as om
from neurosphere_api.ingest.auth import ObservationKind
from neurosphere_api.ingest.content_mapping import (
    ContentError,
    content_body,
    extract_tool_parts,
    has_tool_attributes,
    without_tool_attributes,
)
from neurosphere_api.ingest.reasons import ContentDropReason

__all__ = [
    "DEFAULT_MAX_ITEMS_PER_REQUEST",
    "DEFAULT_MAX_PART_CHARS",
    "EDGE_ACTOR",
    "EDGE_SCOPE_HASH",
    "ENV_MAX_ITEMS_PER_REQUEST",
    "INTERACTION_ENTITY_TYPE",
    "STATUS_GATEWAY_LOG",
    "STATUS_OTLP_TOOL_PARTS",
    "STATUS_SDK",
    "AuditAppender",
    "CaptureJob",
    "CaptureOutcome",
    "EdgeCapture",
    "EdgeCaptureStats",
    "capture_audit_draft",
    "capture_target_for",
    "domain_audit_writer",
    "edge_correlation_id",
    "max_items_per_request_from_env",
    "max_part_chars_of",
    "push_capture_source",
    "source_unverified",
    "surviving_items",
]

#: Per-request cap on items that are captured (PRP-103 Interfaces provided).
ENV_MAX_ITEMS_PER_REQUEST: Final = "NS_INTERACTION_CAPTURE_MAX_ITEMS_PER_REQUEST"
DEFAULT_MAX_ITEMS_PER_REQUEST: Final = 100
#: Per-part cap when the policy sets none.
DEFAULT_MAX_PART_CHARS: Final = 8192
#: What became of one item's content (the ``capture`` field of the content route's answer).
CaptureOutcome = Literal["captured", "skipped_no_policy", "dropped", "shed", "failed"]
#: Source names of the capture status rows, the keys of ``captured_by_source``.
STATUS_SDK: Final = "sdk"
STATUS_OTLP_TOOL_PARTS: Final = "otlp_tool_parts"
STATUS_GATEWAY_LOG: Final = "gateway_log"
_TOOL_PARTS: Final = frozenset({"tool_input", "tool_output"})
#: ``TargetRef.entity_type`` of a captured interaction in audit records.
INTERACTION_ENTITY_TYPE: Final = "interaction"
#: Actor of capture audit records: the platform's ingest edge, never the producer.
EDGE_ACTOR: Final = Actor(
    principal_pseudonym="svc.neurosphere-ingest",
    principal_kind="service_principal",
    on_behalf_of=None,
)
#: Scope hash of edge-originated capture records: a fixed digest, never a user's scope.
EDGE_SCOPE_HASH: Final = sha256_digest({"system_scope": "neurosphere.ingest.capture"})
#: Edge-only failure reason: the pipeline raised instead of returning (never expected).
EDGE_ERROR: Final = "edge_error"
#: Edge-only failure reason: extraction raised (never expected; extraction is pure).
EXTRACTION_FAILED: Final = "extraction_failed"

_CORRELATION: Final = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def max_items_per_request_from_env(environ: Mapping[str, str] | None = None) -> int:
    """``NS_INTERACTION_CAPTURE_MAX_ITEMS_PER_REQUEST`` (default 100; 0 captures nothing).

    Raises ``ValueError`` (naming the variable, not echoing the value) when it is not a
    non-negative integer, so a misconfiguration is reported at startup.
    """
    env = os.environ if environ is None else environ
    raw = env.get(ENV_MAX_ITEMS_PER_REQUEST)
    if raw is None or not raw.strip():
        return DEFAULT_MAX_ITEMS_PER_REQUEST
    try:
        value = int(raw.strip())
    except ValueError:
        raise ValueError(f"{ENV_MAX_ITEMS_PER_REQUEST} must be a non-negative integer") from None
    if value < 0:
        raise ValueError(f"{ENV_MAX_ITEMS_PER_REQUEST} must be a non-negative integer")
    return value


def edge_correlation_id(request_correlation_id: str | None = None) -> str:
    """Audit-safe correlation id for one ingest request.

    The request's correlation id (``x-correlation-id``) when given, in the ``corr-<hex>`` form
    the audit content guard accepts (a dashed GUID outside the allowed slots is refused); else
    a fresh ``ingest-<hex>`` id shared by every item of the request.
    """
    if request_correlation_id:
        candidate = "corr-" + request_correlation_id.replace("-", "")
        if _CORRELATION.fullmatch(candidate):
            return candidate
    return "ingest-" + uuid.uuid4().hex


def _is_dropped_item(item: Any) -> bool:
    """True when ``drop_body_fields`` removes ``item`` whole from a list (OTLP attribute item)."""
    if isinstance(item, dict) and "value" in item:
        key = item.get("key")
        return isinstance(key, str) and is_body_field(key)
    return False


def surviving_items(items: Any) -> list[Any]:
    """The elements of a raw list that ``drop_body_fields`` keeps, in order (index-aligned with
    the dropped document). Anything that is not a list yields nothing."""
    if not isinstance(items, list):
        return []
    return [item for item in items if not _is_dropped_item(item)]


def push_capture_source(kind: ObservationKind) -> CaptureSource:
    """``capture_source`` of pushed content, from how the producer's source is registered."""
    return CAPTURE_SOURCE_GATEWAY_LOG if kind == "gateway" else CAPTURE_SOURCE_EDGE_PUSH


def source_unverified(scope: om.Scope, kind: ObservationKind) -> bool:
    """True for a gateway source in Government: ``not_supported`` there until its message log
    is verified (PRP-111 criterion 7). The edge only admits producers of its own cloud."""
    return kind == "gateway" and scope.cloud == "government"


def max_part_chars_of(policy: CapturePolicy) -> int:
    """The policy's per-part cap, or the default when it sets none."""
    return policy.max_part_chars if policy.max_part_chars is not None else DEFAULT_MAX_PART_CHARS


def extract_span_parts(span: Any) -> ExtractedBody | None:
    """Body parts plus tool parts of one raw OTLP span, in part order; ``None`` without any.

    Body fields are searched with the tool attributes set aside: a tool argument that happens to
    be named ``prompt`` is tool content, so a policy without tool parts must not store it.
    """
    if not has_tool_attributes(span):
        return extract_body_parts(span)
    tools = extract_tool_parts(span)
    body = extract_body_parts(without_tool_attributes(span))
    if not tools:
        return body
    if body is None:
        return ExtractedBody(tuple(tools), field_count=len(tools))
    return ExtractedBody(
        (*body.parts, *tools),  # tool parts come last in part order
        field_count=body.field_count + len(tools),
        skipped=body.skipped,
    )


def capture_target_for(decision: CaptureDecision, *, source_id: str) -> CaptureTarget:
    """The pipeline input for a matched policy; ``source_id`` is the stamped registered source
    the matcher matched on (one of the policy's ``source_ids``)."""
    policy = decision.policy
    return CaptureTarget(
        policy_id=policy.policy_id,
        policy_version=policy.version,
        domain_id=policy.domain,
        source_id=source_id,
        detector_set_version=policy.detector_set_version,
        retention_days=policy.retention_days if policy.retention_days is not None else 90,
        max_per_minute=policy.sampling.max_per_minute,
        redaction_mode=policy.redaction_mode or "redact_all_detections",
        kept_categories=frozenset(c.root for c in policy.kept_categories or []),
        parts=frozenset(p.root for p in policy.parts),
        max_part_chars=max_part_chars_of(policy),
        retention_class=policy.retention_class,
        customer_dictionary_ids=tuple(d.root for d in policy.customer_dictionary_ids or []),
    )


def _agent_id_of(event: TelemetryEvent) -> str | None:
    """The event's ``canonical_agent_id`` text (unvetted; the pipeline vets it), else ``None``."""
    agent = event.canonical_agent_id
    return agent.root if agent is not None else None


def capture_audit_draft(entry: CaptureAuditEvent, *, cloud: str) -> AuditDraft:
    """``interaction.capture`` / ``interaction.capture_dropped`` as an ``after`` record.

    Ids, a state or reason code and a digest of the metadata only. The interaction id is a
    UUID, so the ``interaction:<id>`` pointer sits in ``subject.snapshot_ref`` (a GUID-allowed
    slot of the audit content guard) and in the target canonical id (not a person type).
    """
    ctx = AuditContext.model_validate(
        {
            "actor": EDGE_ACTOR.model_dump(mode="json"),
            "scope_hash": EDGE_SCOPE_HASH,
            "correlation_id": entry.correlation_id,
            "operation": entry.operation,
            "channel": "rest",
            "intent_id": None,
        }
    )
    subject = make_subject(
        f"{cloud}:{entry.customer_id}:neurosphere:{INTERACTION_ENTITY_TYPE}:{entry.interaction_id}",
        INTERACTION_ENTITY_TYPE,
        target_version=str(entry.capture_policy_version),
        state=entry.details(),
        snapshot_ref=interaction_pointer(entry.interaction_id),
    )
    captured = entry.operation == AUDIT_OP_CAPTURE
    detail = (
        f"redaction_state={entry.redaction_state}"
        if captured
        else f"reason={entry.reason or 'redaction_failed'}"
    )
    return build_after(
        ctx,
        subject,
        result="succeeded" if captured else "failed",
        verified=captured,
        detail=detail,
    )


class AuditAppender(Protocol):
    """What the writer needs from :class:`neurosphere_core.audit.AuditRepository`."""

    def append(self, chain_id: str, draft: AuditDraft) -> Awaitable[object]: ...


def domain_audit_writer(repository: AuditAppender, *, cloud: str) -> CaptureAuditWriter:
    """A :data:`CaptureAuditWriter` appending to the event domain's audit chain.

    Any failure (an unencodable domain, the content guard, the store) propagates, so the
    pipeline keeps no content for that capture.
    """

    async def write(entry: CaptureAuditEvent) -> object:
        chain_id = domain_audit_chain_id(entry.customer_id, entry.domain_id)
        return await repository.append(chain_id, capture_audit_draft(entry, cloud=cloud))

    return write


@dataclass(slots=True)
class EdgeCaptureStats:
    """Counters for ``app.state.interaction_capture_stats`` (integers and reason codes only).

    ``captured``, ``capture_failed{reason}`` and ``capture_shed`` are the pipeline's
    :class:`~neurosphere_core.interactions.CaptureStats`; the edge adds
    ``capture_skipped_no_policy`` (through the same stats object), the per-reason breakdown of
    those skips and ``capture_skipped_item_cap``. ``dropped_reasons`` counts content dropped
    while capture was active (PRP-111, :class:`ContentDropReason`). ``captured_by_source`` is
    keyed by capture status row; an OTLP capture counts there only when an allowed tool part was
    among its parts.
    """

    pipeline: CapturePipeline
    capture_skipped_item_cap: int = 0
    skipped_reasons: Counter[str] = field(default_factory=Counter[str])
    dropped_reasons: Counter[str] = field(default_factory=Counter[str])
    captured_by_source: Counter[str] = field(default_factory=Counter[str])

    @property
    def captured(self) -> int:
        return self.pipeline.stats.captured

    @property
    def capture_skipped_no_policy(self) -> int:
        return self.pipeline.stats.capture_skipped_no_policy

    @property
    def capture_failed(self) -> Counter[str]:
        return self.pipeline.stats.capture_failed

    @property
    def capture_shed(self) -> int:
        return self.pipeline.stats.capture_shed

    def snapshot(self) -> dict[str, Any]:
        out = self.pipeline.stats.snapshot()
        out["capture_skipped_item_cap"] = self.capture_skipped_item_cap
        out["skipped_reasons"] = dict(sorted(self.skipped_reasons.items()))
        out["dropped_reasons"] = dict(sorted(self.dropped_reasons.items()))
        out["captured_by_source"] = dict(sorted(self.captured_by_source.items()))
        out["in_flight"] = self.pipeline.in_flight
        return out


@dataclass(frozen=True, slots=True)
class CaptureJob:
    """One telemetry item to capture: where its message sits, its scope, how its source is
    registered, its event and its body. ``span_id`` is used when the event has none."""

    slot: int
    scope: om.Scope
    source_kind: ObservationKind
    event: TelemetryEvent
    body: ExtractedBody = field(repr=False)
    cost_center: str | None = None
    capture_source: CaptureSource = CAPTURE_SOURCE_OTLP_ATTRIBUTES
    span_id: str | None = None


def _status_source(job: CaptureJob, target: CaptureTarget) -> str | None:
    """The status row a successful capture of ``job`` counts under, if any."""
    if job.capture_source == CAPTURE_SOURCE_GATEWAY_LOG:
        return STATUS_GATEWAY_LOG
    if job.capture_source == CAPTURE_SOURCE_EDGE_PUSH:
        return STATUS_SDK
    if any(p.part in _TOOL_PARTS and p.part in target.parts for p in job.body.parts):
        return STATUS_OTLP_TOOL_PARTS
    return None


class EdgeCapture:
    """Matcher + pipeline + audit writer, attached to the ingest service (item 4 builds it).

    ``matcher`` can be swapped with :meth:`replace_matcher` (a refreshed policy snapshot).
    """

    def __init__(
        self,
        matcher: CaptureMatcher,
        pipeline: CapturePipeline,
        audit: CaptureAuditWriter,
        *,
        max_items_per_request: int = DEFAULT_MAX_ITEMS_PER_REQUEST,
    ) -> None:
        if max_items_per_request < 0:
            raise ValueError("max_items_per_request must be non-negative")
        self._matcher = matcher
        self._pipeline = pipeline
        self._audit = audit
        self.max_items_per_request = max_items_per_request
        self.stats = EdgeCaptureStats(pipeline)

    @property
    def matcher(self) -> CaptureMatcher:
        return self._matcher

    @property
    def pipeline(self) -> CapturePipeline:
        return self._pipeline

    def replace_matcher(self, matcher: CaptureMatcher) -> None:
        self._matcher = matcher

    def status(self) -> CaptureOffReason | None:
        """The deployment-wide off reason, or ``None`` when some policy can match."""
        return self._matcher.status()

    @property
    def active(self) -> bool:
        """True when some policy can match (the service's only per-request check)."""
        return self._matcher.status() is None

    def policy_for(
        self, scope: om.Scope, domain_id: str, source_kind: ObservationKind
    ) -> CapturePolicy | None:
        """The policy that would capture this source and domain, or ``None``.

        The same choice ``CaptureMatcher.evaluate`` and :meth:`_decide` make together, without
        an event and so without sampling: the first approved active match in snapshot order,
        which then has to belong to the producer's own customer and cloud.
        """
        if not self.active or self.max_items_per_request < 1:
            return None
        if source_unverified(scope, source_kind):
            return None
        for policy in self._matcher.policies:
            if (
                policy.is_approved_active
                and scope.source_id in policy.source_id_set
                and policy.domain == domain_id
            ):
                owned = policy.customer == scope.customer_id and policy.cloud.root == scope.cloud
                return policy if owned else None
        return None

    # -- per request -------------------------------------------------------------------------
    def collect(self, items: Iterable[Any], *, spans: bool = False) -> list[ExtractedBody | None]:
        """Content parts per item, index-aligned with ``items``; ``None`` for no content or past
        the per-request cap (counted in ``capture_skipped_item_cap``). ``spans`` says the items
        are OTLP spans, whose own tool attributes are content too.

        One cap bounds all captured items. Items with a body part take the slots first, in
        order; items with tool parts only take what is left, in order, so tool calls (which the
        policy may not even allow) never crowd out a prompt later in the batch.
        """
        raw = list(items)
        out: list[ExtractedBody | None] = [None] * len(raw)
        tool_only: list[int] = []
        taken = 0
        for index, item in enumerate(raw):
            tools = spans and has_tool_attributes(item)
            full = taken >= self.max_items_per_request
            if (tools or full) and not find_body_fields(
                without_tool_attributes(item) if tools else item
            ):
                if tools:
                    tool_only.append(index)
                continue
            if full:
                self.stats.capture_skipped_item_cap += 1
                continue
            body = self._extract(item, spans)
            if body is None:
                continue
            if all(part.part in _TOOL_PARTS for part in body.parts):
                tool_only.append(index)  # its body fields were blank
                continue
            out[index] = body
            taken += 1
        for index in tool_only:
            if taken >= self.max_items_per_request:
                self.stats.capture_skipped_item_cap += 1
                continue
            out[index] = self._extract(raw[index], spans)
            if out[index] is not None:
                taken += 1
        return out

    def _extract(self, item: Any, spans: bool) -> ExtractedBody | None:
        try:
            return extract_span_parts(item) if spans else extract_body_parts(item)
        except Exception:
            # Pure code; a failure here is a bug. The item is not captured (counted).
            self.count_failure(EXTRACTION_FAILED)
            return None

    def count_failure(self, reason: str) -> None:
        """Count an edge-side failure under ``capture_failed{reason}`` (a reason code only)."""
        self._pipeline.stats.capture_failed[reason] += 1

    def _decide(self, scope: om.Scope, event: TelemetryEvent) -> CaptureDecision | None:
        domain = event.domain_id.root if event.domain_id is not None else None
        match = self._matcher.evaluate(scope.source_id, domain, event.event_id.root)
        decision = match.decision
        reason: str | None = match.off_reason
        if decision is not None and (
            decision.policy.customer != scope.customer_id
            or decision.policy.cloud.root != scope.cloud
        ):
            # Defence in depth: a policy of another tenant never captures this producer's data.
            decision, reason = None, "domain_mismatch"
        if decision is None:
            self._pipeline.stats.skipped_no_policy()
            self.stats.skipped_reasons[reason or "no_policy"] += 1
        return decision

    def count_dropped(self, reason: ContentDropReason) -> None:
        """Count content dropped at the edge (a reason code only)."""
        self.stats.dropped_reasons[reason.value] += 1

    def _refuse_unverified(self, scope: om.Scope, kind: ObservationKind) -> bool:
        """True, and counted, when a matched policy must not capture from this source."""
        refused = source_unverified(scope, kind)
        if refused:
            self.count_dropped(ContentDropReason.GOVERNMENT_UNVERIFIED)
        return refused

    def count_inactive(self) -> None:
        """Count pushed content that was not looked at because no policy can match."""
        self._pipeline.stats.skipped_no_policy()
        self.stats.skipped_reasons[self.status() or "no_policy"] += 1

    async def capture_content(
        self,
        content: Any,
        *,
        scope: om.Scope,
        event: TelemetryEvent,
        source_kind: ObservationKind,
        correlation_id: str,
    ) -> tuple[CaptureOutcome, TelemetryEvent | None]:
        """Capture the ``ContentEnvelope`` pushed with ``event``; never raises (except
        cancellation). ``content`` is looked at only once a policy matched. The event comes back
        when it now carries a ``payload_ref``."""
        try:
            decision = self._decide(scope, event)
            if decision is None:
                return "skipped_no_policy", None
            if self._refuse_unverified(scope, source_kind):
                return "dropped", None
            if self.max_items_per_request < 1:
                self.stats.capture_skipped_item_cap += 1
                return "dropped", None
            body, span_id = content_body(content, scope=scope, event=event)
            job = CaptureJob(
                0,
                scope,
                source_kind,
                event,
                body,
                capture_source=push_capture_source(source_kind),
                span_id=span_id,
            )
            outcome, captured = await self._capture_matched(job, decision, correlation_id)
        except ContentError as exc:
            self.count_dropped(exc.reason)
            return "dropped", None
        except Exception:
            # Never expected; dropped unlogged, it may carry content (see _capture_one).
            self.count_failure(EDGE_ERROR)
            return "failed", None
        if outcome == "dropped":
            self.count_dropped(ContentDropReason.NO_ALLOWED_PART)
        return outcome, captured

    async def _capture_one(self, job: CaptureJob, correlation_id: str) -> TelemetryEvent | None:
        """Never raises (except cancellation): an exception escaping here would fail the whole
        request through ``gather`` while sibling captures kept running detached, storing
        content for telemetry that is never published."""
        try:
            return await self._try_capture(job, correlation_id)
        except Exception:
            # Never expected (the pipeline turns failures into redaction_failed). The exception
            # is dropped unlogged: it may carry captured text. Telemetry is still accepted.
            self.count_failure(EDGE_ERROR)
            return None

    async def _try_capture(self, job: CaptureJob, correlation_id: str) -> TelemetryEvent | None:
        decision = self._decide(job.scope, job.event)
        if decision is None or self._refuse_unverified(job.scope, job.source_kind):
            return None
        return (await self._capture_matched(job, decision, correlation_id))[1]

    async def _capture_matched(
        self, job: CaptureJob, decision: CaptureDecision, correlation_id: str
    ) -> tuple[CaptureOutcome, TelemetryEvent | None]:
        """Run the pipeline for a matched job: what happened, and the event when it now carries
        a ``payload_ref`` (also a ``redaction_failed`` one)."""
        event = job.event
        domain = event.domain_id.root if event.domain_id is not None else ""
        target = capture_target_for(decision, source_id=job.scope.source_id)
        if not any(part.part in target.parts for part in job.body.parts):
            return "dropped", None  # nothing sent is allowed; the pipeline would store nothing
        capture_event = CaptureEvent(
            cloud=job.scope.cloud,
            customer_id=job.scope.customer_id,
            domain_id=domain,
            source_id=job.scope.source_id,
            event_id=event.event_id.root,
            correlation_id=correlation_id,
            occurred_at=event.event_time.root,
            trace_id=event.trace_id.root if event.trace_id is not None else None,
            span_id=event.span_id.root if event.span_id is not None else job.span_id,
            # The producer's resolved agent; the pipeline keeps it only when it is an agent id of
            # this producer's cloud and customer. Telemetry has no version: never guessed here.
            agent_id=_agent_id_of(event),
            capture_source=job.capture_source,
        )
        ref = await self._pipeline.capture(job.body, target, capture_event, audit=self._audit)
        if ref is None:
            return "shed", None  # the scope and a part matched, so only shedding is left
        captured = event.model_copy(update={"payload_ref": ref})
        if ref.redaction_state == "redaction_failed":
            return "failed", captured
        row = _status_source(job, target)
        if row is not None:
            self.stats.captured_by_source[row] += 1
        return "captured", captured

    async def run(
        self, jobs: Sequence[CaptureJob], correlation_id: str
    ) -> list[tuple[CaptureJob, TelemetryEvent]]:
        """Capture every job concurrently (the pipeline bounds in-flight work and sheds the
        rest); return the jobs whose event now carries a ``payload_ref``."""
        results = await asyncio.gather(*(self._capture_one(job, correlation_id) for job in jobs))
        return [(job, event) for job, event in zip(jobs, results, strict=True) if event is not None]
