"""Pure planning: which subjects a campaign asks, and which cycle is current (PRP-130 item 2).

:func:`plan_campaign` is a pure function of the campaign, a catalog snapshot (:class:`SubjectFact`
rows already read in the campaign's own scope) and the clock. It never reads a store, so the same
inputs give the same obligations with the same deterministic ids. A subject outside the campaign's
domain, of the wrong type, not ``active`` or without a selected tag is never planned.

Cadence: cycle ``k`` is due ``first_due_at + (k-1) * cadence_days`` and opens when cycle ``k-1``
falls due (cycle 1 opens at activation; activation needs a future ``first_due_at``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from neurosphere_contracts.risk.v1.attestation import Attestation

from neurosphere_core.catalog.attestation.models import (
    SCHEMA_VERSION,
    AttestationCampaign,
    Obligation,
    ObligationMeta,
    format_ts,
    obligation_id,
    parse_ts,
)

__all__ = ["OwnerFact", "SubjectFact", "current_cycle", "cycle_due", "plan_campaign"]

_SUBJECT_TYPE = {"owner_recertification": "owner", "agent_attestation": "agent"}


@dataclass(frozen=True, slots=True)
class OwnerFact:
    owner_id: str
    owner_kind: str
    """``person``, ``group``, ``team`` or ``service_principal``."""
    principal_id: str | None
    active: bool

    @property
    def is_person(self) -> bool:
        return self.owner_kind == "person" and self.principal_id is not None


@dataclass(frozen=True, slots=True)
class SubjectFact:
    """What the planner and the attest check need to know about one catalog subject."""

    subject_id: str
    subject_type: str
    domain_id: str
    active: bool
    tags: tuple[str, ...]
    owners: tuple[OwnerFact, ...]
    maker: str | None = None
    """Person who first recorded the subject (revision 1), when known."""


def cycle_due(campaign: AttestationCampaign, cycle: int) -> datetime:
    first = parse_ts(campaign.first_due_at)
    if campaign.cadence_days is None:
        return first
    return first + timedelta(days=campaign.cadence_days * (cycle - 1))


def current_cycle(campaign: AttestationCampaign, now: datetime) -> int:
    """The newest cycle that has opened at ``now`` (1-based)."""
    first = parse_ts(campaign.first_due_at)
    if campaign.cadence_days is None or now < first:
        return 1
    return int((now - first) // timedelta(days=campaign.cadence_days)) + 2


def _selected(campaign: AttestationCampaign, fact: SubjectFact) -> bool:
    if fact.domain_id != campaign.domain_id or not fact.active:
        return False
    if fact.subject_type != _SUBJECT_TYPE[campaign.attestation_kind]:
        return False
    wanted = set(campaign.selector.tags)
    return not wanted or bool(wanted & set(fact.tags))


def plan_campaign(
    campaign: AttestationCampaign, facts: Sequence[SubjectFact], *, cycle: int
) -> list[Obligation]:
    """One pending obligation per selected subject for ``cycle``, ordered by subject id."""
    due = format_ts(cycle_due(campaign, cycle))
    planned: list[Obligation] = []
    for fact in sorted(facts, key=lambda f: f.subject_id):
        if not _selected(campaign, fact):
            continue
        active = [o for o in fact.owners if o.active]
        persons = sorted({o.principal_id for o in active if o.is_person and o.principal_id})
        curator = any(not o.is_person for o in active)
        if campaign.attestation_kind == "owner_recertification":
            persons = [o.principal_id for o in active if o.is_person and o.principal_id]
            curator = not persons
        record = Attestation.model_validate(
            {
                "schema_version": SCHEMA_VERSION,
                "attestation_id": obligation_id(
                    campaign.customer_id,
                    campaign.domain_id,
                    campaign.campaign_id,
                    fact.subject_id,
                    cycle,
                ),
                "cloud": campaign.cloud,
                "customer_id": campaign.customer_id,
                "domain_id": campaign.domain_id,
                "subject_id": fact.subject_id,
                "attestation_kind": campaign.attestation_kind,
                "campaign_id": campaign.campaign_id,
                "statement_code": None,
                "status": "pending",
                "due_at": due,
                "attested_by": None,
                "attested_at": None,
                "evidence_ids": [],
            }
        )
        meta = ObligationMeta(
            subject_type=fact.subject_type,  # type: ignore[arg-type]
            cycle=cycle,
            owner_person_ids=tuple(persons),
            curator_attests=curator,
        )
        planned.append(Obligation(attestation=record, meta=meta))
    return planned
