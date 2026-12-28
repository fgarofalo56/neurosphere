"""The shadow-AI identity rule ``detect.shadow_ai_identity`` (PRP-126 item 6).

One ``shadow_ai_finding`` per known application that shows sign-ins (or consent grants) in the
window and is not sanctioned. Advisory, rule based, no score. The finding says "sign-ins to an
application on the known list", never "AI use".

What a finding carries, as evidence tokens (``opaque_id``s): the application key, the evidence
window, first and last day seen, total sign-ins over the days that were not suppressed, the peak
daily distinct-user count (or ``lt<N>`` when every day was a small group), the latest consent
counts, which source answered and which did not, and whether the catalog check ran. No person
identifier of any kind, not even a pseudonym.

The finding id hashes the rule, subject and application id only, so a re-run with the same data
re-puts the same recommendation and a re-run with new counts updates it (no duplicate).

Honesty rules: no observations at all means the identity source was not collected (coverage
``not_evaluated``, nothing emitted, no estimate). A truncated or failed read never turns into "no
shadow AI"; a failed catalog read never turns into "sanctioned" (the finding is kept and marked).
Cloud-app discovery is not built (Graph beta only), so every finding is ``partial``.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Final

from neurosphere_core.detections.models import CoverageStatus, Finding, RuleResult
from neurosphere_core.detections.shadow_ai.reader import (
    AiAppObservation,
    AiAppObservationReader,
    Count,
)
from neurosphere_core.detections.shadow_ai.sanctioned import SanctionedResolver

__all__ = [
    "KIND_SHADOW_AI_FINDING",
    "REASON_IDENTITY_NOT_COLLECTED",
    "RULE_SHADOW_AI_IDENTITY",
    "RULE_SHADOW_AI_IDENTITY_VERSION",
    "SOURCE_CLOUD_APP_DISCOVERY",
    "SOURCE_CONSENT",
    "SOURCE_SIGN_INS",
    "ShadowAiIdentityResult",
    "ShadowAiIdentityRule",
]

logger = logging.getLogger(__name__)

RULE_SHADOW_AI_IDENTITY: Final = "detect.shadow_ai_identity"
RULE_SHADOW_AI_IDENTITY_VERSION: Final = "1.0.0"
KIND_SHADOW_AI_FINDING: Final = "shadow_ai_finding"
REASON_IDENTITY_NOT_COLLECTED: Final = "identity_source_not_collected"
SOURCE_SIGN_INS: Final = "identity_sign_ins"
SOURCE_CONSENT: Final = "consent_grants"
#: Not built: Defender for Cloud Apps discovery is Graph beta only (verification file).
SOURCE_CLOUD_APP_DISCOVERY: Final = "cloud_app_discovery"


@dataclass(frozen=True, slots=True)
class ShadowAiIdentityResult(RuleResult):
    """``RuleResult`` plus why observed applications produced no finding, and source status."""

    skipped_by_reason: dict[str, int] = field(default_factory=lambda: {})
    sources: dict[str, str] = field(default_factory=lambda: {})


def _day(value: date) -> str:
    return value.strftime("%Y%m%d")


def _count_token(count: Count) -> str:
    if count.value is not None:
        return str(count.value)
    if count.suppressed_below is not None:
        return f"lt{count.suppressed_below}"
    return "unknown"


@dataclass(frozen=True, slots=True)
class _AppSummary:
    key: str
    app_id: str
    first_seen: date | None
    last_seen: date | None
    sign_ins: int | None
    suppressed_days: int
    peak_users: Count
    consent_admin: Count
    consent_user: Count
    sign_ins_source: bool
    consent_source: bool
    #: Observed days whose sign-ins are unknown (a truncated read, or sign-ins switched off).
    unknown_days: int = 0

    @property
    def seen(self) -> bool:
        return (
            self.first_seen is not None
            or (self.consent_admin.value or 0) > 0
            or (
                (self.consent_user.value or 0) > 0 or self.consent_user.suppressed_below is not None
            )
        )


def _summarise(rows: list[AiAppObservation]) -> _AppSummary:
    rows = sorted(rows, key=lambda r: r.day)
    active = [r for r in rows if r.signed_in]
    exact_days = [r for r in rows if r.sign_ins.value is not None]
    suppressed = [r for r in rows if r.users.suppressed_below is not None]
    known_users = [r.users.value for r in rows if r.users.value is not None]
    if known_users and max(known_users) > 0:
        peak = Count(max(known_users))
    elif suppressed:
        peak = Count(suppressed_below=max(r.users.suppressed_below or 0 for r in suppressed))
    elif known_users:
        peak = Count(0)
    else:
        peak = Count()
    consent_rows = [r for r in rows if r.consent_admin.known or r.consent_user.known]
    latest = consent_rows[-1] if consent_rows else None
    return _AppSummary(
        key=rows[-1].app_key,
        app_id=rows[-1].app_id,
        first_seen=active[0].day if active else None,
        last_seen=active[-1].day if active else None,
        sign_ins=sum(r.sign_ins.value or 0 for r in exact_days) if exact_days else None,
        suppressed_days=len(suppressed),
        peak_users=peak,
        consent_admin=latest.consent_admin if latest else Count(),
        consent_user=latest.consent_user if latest else Count(),
        sign_ins_source=any(r.sign_ins.known or r.users.known for r in rows),
        consent_source=latest is not None,
        unknown_days=sum(1 for r in rows if not r.users.known and r.sign_ins.value is None),
    )


class ShadowAiIdentityRule:
    rule_id = RULE_SHADOW_AI_IDENTITY

    def __init__(
        self,
        *,
        cloud: str,
        customer_id: str,
        reader: AiAppObservationReader,
        resolver: SanctionedResolver,
        domain_id: str | None = None,
        window_days: int = 30,
    ) -> None:
        self._cloud = cloud
        self._customer = customer_id
        self._reader = reader
        self._resolver = resolver
        self._domain = domain_id
        self._window_days = window_days

    def _subject(self, key: str) -> str:
        return f"{self._cloud}:{self._customer}:entra:ai_application:{key}"

    async def evaluate(self) -> ShadowAiIdentityResult:
        read = await self._reader.read()
        if read.status != "ok":
            return ShadowAiIdentityResult(
                rule_id=self.rule_id,
                coverage=CoverageStatus.UNKNOWN,
                reason=read.reason or "usage_read_failed",
                sources=_sources(None, None),
            )
        by_app: dict[str, list[AiAppObservation]] = defaultdict(list)
        for obs in read.observations:
            by_app[obs.app_id].append(obs)
        if not by_app:
            # Nothing collected is not "no shadow AI": no estimate, no finding.
            return ShadowAiIdentityResult(
                rule_id=self.rule_id,
                coverage=CoverageStatus.NOT_EVALUATED,
                reason=REASON_IDENTITY_NOT_COLLECTED,
                truncated=read.truncated,
                skipped_invalid=read.skipped_invalid,
                sources=_sources(False, False),
            )
        summaries = sorted((_summarise(rows) for rows in by_app.values()), key=lambda s: s.key)
        if not any(s.sign_ins_source or s.consent_source for s in summaries):
            # Every stored day is unknown: that is not an evaluation either.
            return ShadowAiIdentityResult(
                rule_id=self.rule_id,
                coverage=CoverageStatus.NOT_EVALUATED,
                reason=REASON_IDENTITY_NOT_COLLECTED,
                truncated=read.truncated,
                skipped_invalid=read.skipped_invalid,
                sources=_sources(False, False),
            )
        seen = [s for s in summaries if s.seen]
        skipped: dict[str, int] = defaultdict(int)
        skipped["not_seen_in_window"] = len(summaries) - len(seen)
        sanctioned = await self._resolver.resolve([s.app_id for s in seen])
        findings: list[Finding] = []
        window = (min(o.day for o in read.observations), max(o.day for o in read.observations))
        for summary in seen:
            if summary.app_id in sanctioned.sanctioned:
                skipped["sanctioned"] += 1
                continue
            findings.append(self._finding(summary, window, sanctioned.catalog_checked))
        sign_ins_any = any(s.sign_ins_source for s in summaries)
        consent_any = any(s.consent_source for s in summaries)
        logger.info(
            "shadow-ai identity rule evaluated",
            extra={
                "event": "worker.shadow_ai_identity_evaluated",
                "findings": len(findings),
                "sanctioned": skipped["sanctioned"],
                "truncated": read.truncated,
                "catalog_checked": sanctioned.catalog_checked,
            },
        )
        return ShadowAiIdentityResult(
            rule_id=self.rule_id,
            # Cloud-app discovery is never collected, so the result is always partial.
            coverage=CoverageStatus.PARTIAL,
            reason=sanctioned.reason
            if not sanctioned.catalog_checked
            else ("usage_read_truncated" if read.truncated else None),
            findings=tuple(findings),
            truncated=read.truncated,
            skipped_invalid=read.skipped_invalid,
            skipped_by_reason={k: v for k, v in skipped.items() if v},
            sources=_sources(sign_ins_any, consent_any),
        )

    def _finding(
        self, summary: _AppSummary, window: tuple[date, date], catalog_checked: bool
    ) -> Finding:
        sources = _sources(summary.sign_ins_source, summary.consent_source)
        evidence = [
            f"app:{summary.key}",
            "basis:sign_ins_to_listed_application",
            f"window:{_day(window[0])}-{_day(window[1])}",
            f"window_days:{self._window_days}",
            f"first_seen:{_day(summary.first_seen) if summary.first_seen else 'unknown'}",
            f"last_seen:{_day(summary.last_seen) if summary.last_seen else 'unknown'}",
            f"sign_ins:{'unknown' if summary.sign_ins is None else summary.sign_ins}",
            f"suppressed_days:{summary.suppressed_days}",
            f"peak_daily_users:{_count_token(summary.peak_users)}",
            f"consent_admin:{_count_token(summary.consent_admin)}",
            f"consent_user:{_count_token(summary.consent_user)}",
            *(f"source:{name}={status}" for name, status in sources.items()),
            f"catalog_check:{'ok' if catalog_checked else 'unavailable'}",
        ]
        if summary.unknown_days:
            evidence.append(f"unknown_days:{summary.unknown_days}")
        return Finding(
            rule_id=self.rule_id,
            rule_version=RULE_SHADOW_AI_IDENTITY_VERSION,
            kind=KIND_SHADOW_AI_FINDING,
            subject_id=self._subject(summary.key),
            observed=summary.app_id,
            evidence=tuple(evidence),
            coverage="partial",
            domain_id=self._domain,
        )


def _sources(sign_ins: bool | None, consent: bool | None) -> dict[str, str]:
    def status(value: bool | None) -> str:
        if value is None:
            return "unknown"
        return "collected" if value else "not_collected"

    return {
        SOURCE_SIGN_INS: status(sign_ins),
        SOURCE_CONSENT: status(consent),
        SOURCE_CLOUD_APP_DISCOVERY: "not_collected",
    }
