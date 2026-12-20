"""AI system register, recorded risk tiers and impact assessments (PRP-127).

The register is the customer's record: who grouped which agents and deployments into a system,
who recorded which tier on which answers and when, and which assessment version a reviewer
approved. NeuroSphere never computes, suggests or states a tier (owner decision GD-15).

The Cosmos implementation lives in :mod:`neurosphere_core.risk.cosmos_store` and is imported
lazily by its users, so importing this package never pulls the Azure SDK.
"""

from __future__ import annotations

from neurosphere_core.risk.models import (
    ASSESSMENT_REVIEW_ACTION_KIND,
    MEMBER_NOT_VISIBLE,
    OPERATION_ASSESSMENT_DRAFT,
    OPERATION_ASSESSMENT_REVIEW_APPLIED,
    OPERATION_ASSESSMENT_SUBMIT,
    OPERATION_DETERMINATION_RECORD,
    OPERATION_SYSTEM_REGISTER,
    OPERATION_SYSTEM_RETIRE,
    OPERATION_SYSTEM_UPDATE,
    UNKNOWN_CONTROL_ID,
    StoredAssessment,
    StoredDetermination,
    StoredSystem,
    ai_system_canonical_id,
    assessment_canonical_id,
    assessment_version_ref,
    review_item_id_for,
)
from neurosphere_core.risk.service import (
    AssessmentSectionInput,
    DeterminationInput,
    MemberInfo,
    MemberLookup,
    ReviewSyncResult,
    RiskRegisterReader,
    RiskRegisterService,
    SystemInput,
)
from neurosphere_core.risk.store import (
    AiSystemStore,
    DeterminationStore,
    ImpactAssessmentStore,
    InMemoryRiskDocuments,
    RiskDocuments,
    RiskStores,
    in_memory_risk_stores,
)
from neurosphere_core.risk.template_loader import (
    AssessmentTemplate,
    QuestionnaireTemplate,
    TemplateSet,
    load_templates,
    shipped_templates,
)

__all__ = [
    "ASSESSMENT_REVIEW_ACTION_KIND",
    "MEMBER_NOT_VISIBLE",
    "OPERATION_ASSESSMENT_DRAFT",
    "OPERATION_ASSESSMENT_REVIEW_APPLIED",
    "OPERATION_ASSESSMENT_SUBMIT",
    "OPERATION_DETERMINATION_RECORD",
    "OPERATION_SYSTEM_REGISTER",
    "OPERATION_SYSTEM_RETIRE",
    "OPERATION_SYSTEM_UPDATE",
    "UNKNOWN_CONTROL_ID",
    "AiSystemStore",
    "AssessmentSectionInput",
    "AssessmentTemplate",
    "DeterminationInput",
    "DeterminationStore",
    "ImpactAssessmentStore",
    "InMemoryRiskDocuments",
    "MemberInfo",
    "MemberLookup",
    "QuestionnaireTemplate",
    "ReviewSyncResult",
    "RiskDocuments",
    "RiskRegisterReader",
    "RiskRegisterService",
    "RiskStores",
    "StoredAssessment",
    "StoredDetermination",
    "StoredSystem",
    "SystemInput",
    "TemplateSet",
    "ai_system_canonical_id",
    "assessment_canonical_id",
    "assessment_version_ref",
    "in_memory_risk_stores",
    "load_templates",
    "review_item_id_for",
    "shipped_templates",
]
