"""Unused and excess-write rules: evidence rules and counted reasons (PRP-119 criteria 4-5)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from neurosphere_core.detections import finding_to_recommendation
from neurosphere_core.detections.models import CoverageStatus
from neurosphere_core.detections.over_privilege import (
    EntitlementUse,
    EntitlementUseRead,
    ExcessWriteEntitlementRule,
    UnusedEntitlementRule,
)

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
SUBJECT = "commercial:acme:foundry:agent_version:bot/v1"
TARGET = "commercial:acme:foundry:grounding_source:idx"


def use(**over: object) -> EntitlementUse:
    base = EntitlementUse(
        subject_id=SUBJECT,
        subject_type="agent_version",
        identity_id="commercial:acme:entra:workload_identity:c-1",
        identity_collection="collected",
        runs_as_edge_id="commercial:acme:entra:runs_as:r1",
        entitlement_edge_id="commercial:acme:entra:entitled_to:e1",
        target_id=TARGET,
        target_type="grounding_source",
        access="write",
        usage_signal="reads_writes",
        used_modes=frozenset(),
        has_activity=True,
        domain_id="commercial:acme:neurosphere:domain:d1",
    )
    return replace(base, **over)  # type: ignore[arg-type]


class Reader:
    def __init__(self, *entries: EntitlementUse, truncated: bool = False) -> None:
        self._read = EntitlementUseRead(entries=entries, truncated=truncated)
        self.windows: list[int] = []

    async def read(self, window_days: int) -> EntitlementUseRead:
        self.windows.append(window_days)
        return self._read


class Failing:
    async def read(self, window_days: int) -> EntitlementUseRead:
        raise RuntimeError("boom")


async def test_unused_finding_has_edge_identity_and_run_as_evidence() -> None:
    reader = Reader(use())
    result = await UnusedEntitlementRule(reader, window_days=30).evaluate()
    assert reader.windows == [30]
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.kind == "unused_entitlement"
    assert finding.evidence == (
        "commercial:acme:entra:entitled_to:e1",
        "commercial:acme:entra:workload_identity:c-1",
        "commercial:acme:entra:runs_as:r1",
    )
    rec = finding_to_recommendation(
        finding,
        cloud="commercial",
        customer_id="acme",
        domain_id="commercial:acme:neurosphere:domain:d1",
        now=NOW,
        interval_seconds=3600.0,
    )
    assert rec.advisory is True
    assert rec.method == "rule"
    assert rec.score is None


async def test_used_target_is_not_unused() -> None:
    result = await UnusedEntitlementRule(
        Reader(use(used_modes=frozenset({"read"}))), window_days=30
    ).evaluate()
    assert result.findings == ()


async def test_no_activity_evidence_gives_no_finding_and_is_counted() -> None:
    result = await UnusedEntitlementRule(Reader(use(has_activity=False)), window_days=30).evaluate()
    assert result.findings == ()
    assert result.skipped_by_reason == {"no_activity_evidence": 1}  # type: ignore[attr-defined]


async def test_uncollected_identity_and_missing_signal_are_counted() -> None:
    reader = Reader(
        use(identity_collection="partial"),
        use(usage_signal=None, target_type="mcp_server", target_id="x:y:z:mcp_server:m"),
    )
    result = await UnusedEntitlementRule(reader, window_days=30).evaluate()
    assert result.findings == ()
    assert result.skipped_by_reason == {  # type: ignore[attr-defined]
        "entitlement_not_collected": 1,
        "usage_signal_unavailable": 1,
    }


async def test_one_finding_per_subject_and_target() -> None:
    reader = Reader(
        use(entitlement_edge_id="commercial:acme:entra:entitled_to:e1"),
        use(entitlement_edge_id="commercial:acme:entra:entitled_to:e2", access="read"),
    )
    result = await UnusedEntitlementRule(reader, window_days=30).evaluate()
    assert len(result.findings) == 1
    assert len(result.findings[0].evidence) == 4


async def test_excess_write_needs_reads_only() -> None:
    rule = ExcessWriteEntitlementRule
    reads = await rule(Reader(use(used_modes=frozenset({"read"}))), window_days=30).evaluate()
    assert [f.kind for f in reads.findings] == ["excess_write_entitlement"]
    both = await rule(
        Reader(use(used_modes=frozenset({"read", "write"}))), window_days=30
    ).evaluate()
    assert both.findings == ()
    unused = await rule(Reader(use()), window_days=30).evaluate()
    assert unused.findings == ()  # nothing observed is the unused rule's finding, not this one


async def test_excess_write_ignores_read_entitlements_and_models() -> None:
    entries = (
        use(access="read", used_modes=frozenset({"read"})),
        use(
            target_type="model_deployment",
            usage_signal="uses_model",
            used_modes=frozenset({"use"}),
        ),
    )
    result = await ExcessWriteEntitlementRule(Reader(*entries), window_days=30).evaluate()
    assert result.findings == ()


async def test_truncated_read_is_partial_and_never_a_clean_bill() -> None:
    result = await UnusedEntitlementRule(Reader(truncated=True), window_days=30).evaluate()
    assert result.coverage is CoverageStatus.PARTIAL
    assert result.truncated is True
    assert result.reason == "scan_truncated"


async def test_failed_read_is_unknown_and_emits_nothing() -> None:
    result = await UnusedEntitlementRule(Failing(), window_days=30).evaluate()
    assert result.coverage is CoverageStatus.UNKNOWN
    assert result.findings == ()


async def test_finding_ids_are_deterministic() -> None:
    rule = UnusedEntitlementRule(Reader(use()), window_days=30)
    first = (await rule.evaluate()).findings[0]
    second = (await rule.evaluate()).findings[0]
    assert first == second
