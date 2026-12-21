"""Owner re-attestation campaigns (PRP-130).

The Cosmos implementation is :mod:`neurosphere_core.catalog.attestation.cosmos_store`; it is
imported lazily by its users, so importing this package never pulls the Azure SDK.
"""

from __future__ import annotations

from neurosphere_core.catalog.attestation.evidence import campaign_evidence
from neurosphere_core.catalog.attestation.models import (
    ALLOWED_STATEMENTS,
    AttestationCampaign,
    CampaignSelector,
    Obligation,
    ObligationMeta,
    StoredCampaign,
    StoredObligation,
    attestation_canonical_id,
    campaign_canonical_id,
    obligation_id,
    review_item_id_for,
)
from neurosphere_core.catalog.attestation.planner import (
    OwnerFact,
    SubjectFact,
    current_cycle,
    cycle_due,
    plan_campaign,
)
from neurosphere_core.catalog.attestation.reminders import ReminderPlan, plan_reminders
from neurosphere_core.catalog.attestation.state import is_sealed
from neurosphere_core.catalog.attestation.store import (
    AttestationStore,
    AttestationStores,
    CampaignStore,
    in_memory_attestation_stores,
)

__all__ = [
    "ALLOWED_STATEMENTS",
    "AttestationCampaign",
    "AttestationStore",
    "AttestationStores",
    "CampaignSelector",
    "CampaignStore",
    "Obligation",
    "ObligationMeta",
    "OwnerFact",
    "ReminderPlan",
    "StoredCampaign",
    "StoredObligation",
    "SubjectFact",
    "attestation_canonical_id",
    "campaign_canonical_id",
    "campaign_evidence",
    "current_cycle",
    "cycle_due",
    "in_memory_attestation_stores",
    "is_sealed",
    "obligation_id",
    "plan_campaign",
    "plan_reminders",
    "review_item_id_for",
]
