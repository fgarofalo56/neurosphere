"""Campaign evidence record for auditors (PRP-130 item 2).

Counts by status plus one row per obligation: attestation id, kind, status, due and attested times,
statement code and the pseudonymous attestor id, with a ``sha256`` of the canonical bytes. No
names, notes, campaign or entity titles. It carries no verdict and no percentage: it states what
was recorded, not that anything is compliant. ``truncated`` says when the row cap cut the list.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Final

from neurosphere_core.audit.canonical import sha256_digest
from neurosphere_core.catalog.attestation.models import (
    AttestationCampaign,
    Obligation,
    format_ts,
)

__all__ = ["MAX_EVIDENCE_ROWS", "campaign_evidence"]

MAX_EVIDENCE_ROWS: Final = 2000
_STATUSES: Final = ("pending", "attested", "overdue", "waived")


def campaign_evidence(
    campaign: AttestationCampaign,
    obligations: Sequence[Obligation],
    *,
    generated_at: datetime,
    truncated: bool = False,
) -> dict[str, Any]:
    """The evidence document; ``sha256`` covers every other field."""
    counts: dict[str, int] = dict.fromkeys(_STATUSES, 0)
    rows: list[dict[str, Any]] = []
    for item in sorted(obligations, key=lambda o: o.attestation_id):
        counts[item.status] = counts.get(item.status, 0) + 1
        if len(rows) >= MAX_EVIDENCE_ROWS:
            truncated = True
            continue
        record = item.attestation
        rows.append(
            {
                "attestation_id": item.attestation_id,
                "attestation_kind": record.attestation_kind,
                "status": record.status,
                "cycle": item.meta.cycle,
                "due_at": record.due_at.root,
                "attested_at": None if record.attested_at is None else record.attested_at.root,
                "attested_by": None if record.attested_by is None else record.attested_by.root,
                "statement_code": record.statement_code,
                "corrects": item.meta.corrects,
            }
        )
    body: dict[str, Any] = {
        "campaign_id": campaign.campaign_id,
        "domain_id": campaign.domain_id,
        "attestation_kind": campaign.attestation_kind,
        "campaign_status": campaign.status,
        "generated_at": format_ts(generated_at),
        "counts": counts,
        "total": sum(counts.values()),
        "truncated": truncated,
        "attestations": rows,
    }
    return {**body, "sha256": sha256_digest(body)}
