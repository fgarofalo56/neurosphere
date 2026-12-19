"""Shadow-AI discovery from identity data (PRP-126).

The ``entra_shadow_ai`` connector writes per-application, per-day aggregates of sign-ins and
consent grants to known AI applications; ``ShadowAiIdentityRule`` turns them into advisory
``shadow_ai_finding`` recommendations, one per unsanctioned application. Counts and application
identifiers only: no person identifier, not even a pseudonym.
"""

from neurosphere_core.detections.shadow_ai.codec import (
    feature_for,
    normalise_app_id,
    parse_report_id,
    report_id,
)
from neurosphere_core.detections.shadow_ai.known_apps import (
    KnownAiApp,
    KnownAiApps,
    KnownAppsError,
)
from neurosphere_core.detections.shadow_ai.reader import (
    AiAppObservation,
    AiAppObservationRead,
    AiAppObservationReader,
    Count,
    UsageReportObservationReader,
    decode_report,
)
from neurosphere_core.detections.shadow_ai.rule import (
    KIND_SHADOW_AI_FINDING,
    RULE_SHADOW_AI_IDENTITY,
    RULE_SHADOW_AI_IDENTITY_VERSION,
    ShadowAiIdentityResult,
    ShadowAiIdentityRule,
)
from neurosphere_core.detections.shadow_ai.sanctioned import (
    CatalogAppLookup,
    CatalogAppMatch,
    RepositoryAliasLookup,
    SanctionedRead,
    SanctionedResolver,
    parse_approved,
)
from neurosphere_core.detections.shadow_ai.settings import ShadowAiSettings, build_shadow_ai_rule

__all__ = [
    "KIND_SHADOW_AI_FINDING",
    "RULE_SHADOW_AI_IDENTITY",
    "RULE_SHADOW_AI_IDENTITY_VERSION",
    "AiAppObservation",
    "AiAppObservationRead",
    "AiAppObservationReader",
    "CatalogAppLookup",
    "CatalogAppMatch",
    "Count",
    "KnownAiApp",
    "KnownAiApps",
    "KnownAppsError",
    "RepositoryAliasLookup",
    "SanctionedRead",
    "SanctionedResolver",
    "ShadowAiIdentityResult",
    "ShadowAiIdentityRule",
    "ShadowAiSettings",
    "UsageReportObservationReader",
    "build_shadow_ai_rule",
    "decode_report",
    "feature_for",
    "normalise_app_id",
    "parse_approved",
    "parse_report_id",
    "report_id",
]
