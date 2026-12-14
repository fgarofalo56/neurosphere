# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
    constr,
)

from . import canonical_id


class CatalogCommon(RootModel[Any]):
    root: Annotated[Any, Field(title="CatalogCommon")]
    """
    Shared definitions for catalog v1. Definition library only: it declares no root instance shape and is never validated against directly, so it has no examples.
    """


class SchemaVersion(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(pattern="^1\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)$")]
    """
    Contract version of the document; major 1 for every catalog v1 schema.
    """


class CanonicalId(RootModel[canonical_id.CanonicalId]):
    root: canonical_id.CanonicalId


class Timestamp(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(pattern="^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\\.[0-9]{1,9})?Z$"),
    ]
    """
    RFC 3339 timestamp in UTC (Z suffix required; no offsets).
    """


class Date(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(pattern="^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
    """
    RFC 3339 full-date.
    """


class EntityVersion(RootModel[StrictInt]):
    root: Annotated[StrictInt, Field(ge=1)]
    """
    Monotonic document version, incremented on every accepted write.
    """


class Etag(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(max_length=256, min_length=1)]
    """
    Opaque optimistic-concurrency token. A mismatch on write returns the stale_version error.
    """


class Cloud(RootModel[Literal["commercial", "government"]]):
    root: Literal["commercial", "government"]
    """
    Sovereign cloud boundary. Government data is never bridged to Commercial.
    """


class CustomerId(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(max_length=128, pattern="^[a-z0-9._-]+$")]
    """
    Customer segment of the canonical ID grammar.
    """


class Token(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(max_length=128, pattern="^[a-z0-9][a-z0-9._-]*$")]
    """
    Lowercase identifier token (source IDs, platforms, providers, kinds).
    """


class LifecycleStatus(RootModel[Literal["draft", "active", "deprecated", "retired"]]):
    root: Literal["draft", "active", "deprecated", "retired"]
    """
    Entity lifecycle state.
    """


class Classification(
    RootModel[Literal["public", "internal", "confidential", "restricted", "unknown"]]
):
    root: Literal["public", "internal", "confidential", "restricted", "unknown"] = "unknown"
    """
    Data classification label; unknown when not yet classified.
    """


class DisplayName(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(max_length=256, min_length=1, pattern="^[^\\u0000-\\u001f\\u007f]+$"),
    ]
    """
    Human-readable label for a non-person entity. Never a person's name.
    """


class Attributes(
    RootModel[
        dict[
            Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$", strict=True)],
            constr(max_length=1024, strict=True) | StrictFloat | StrictBool | None,
        ]
    ]
):
    root: dict[
        Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$", strict=True)],
        constr(max_length=1024, strict=True) | StrictFloat | StrictBool | None,
    ]
    """
    Extension point: scalar values only (string, number, boolean, null); keys are lowercase snake_case. Nested objects and arrays are rejected.
    """


class EvidenceId(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(pattern="^[A-Za-z0-9][A-Za-z0-9._:/=-]{0,255}$")]
    """
    Reference to an evidence record (trace, span, access log, audit record or steward decision). A pointer, never the evidence payload.
    """


class ExternalAssetRef(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(
            max_length=1024,
            min_length=1,
            pattern="^[^?\\x00-\\x1f\\x7f]+$",
            title="ExternalAssetRef",
        ),
    ]
    """
    Reference to a role, scope or asset in a customer system (an Azure resource id, a storage or database URI, a catalog qualified name or a plain name); a pointer, never fetched. A query string, a control character and a user:password@ userinfo are refused, so no SAS token, signed URL or embedded credential can be stored. The user:password@ rule is a not clause that the generated models drop; the character rule is kept.
    """


class RelationType(
    RootModel[
        Literal[
            "invokes",
            "delegates_to",
            "uses_model",
            "reads",
            "writes",
            "grounded_by",
            "owned_by",
            "depends_on",
            "supersedes",
            "grants_access_to",
            "runs_as",
            "entitled_to",
        ]
    ]
):
    root: Literal[
        "invokes",
        "delegates_to",
        "uses_model",
        "reads",
        "writes",
        "grounded_by",
        "owned_by",
        "depends_on",
        "supersedes",
        "grants_access_to",
        "runs_as",
        "entitled_to",
    ]
    """
    Relation name in wire form (lowercase snake_case of INVOKES, DELEGATES_TO, USES_MODEL, READS, WRITES, GROUNDED_BY, OWNED_BY, DEPENDS_ON, SUPERSEDES, GRANTS_ACCESS_TO, RUNS_AS, ENTITLED_TO).
    """


class EntityType(
    RootModel[
        Literal[
            "person",
            "agent",
            "agent_version",
            "model_deployment",
            "grounding_source",
            "tool",
            "service",
            "domain",
            "owner",
            "policy",
            "recommendation",
            "run_reference",
            "grant",
            "mcp_server",
            "workload_identity",
        ]
    ]
):
    root: Literal[
        "person",
        "agent",
        "agent_version",
        "model_deployment",
        "grounding_source",
        "tool",
        "service",
        "domain",
        "owner",
        "policy",
        "recommendation",
        "run_reference",
        "grant",
        "mcp_server",
        "workload_identity",
    ]
    """
    Catalog entity type; equals the type segment of the entity's canonical ID.
    """


class RelationStatus(RootModel[Literal["asserted", "inferred", "curated"]]):
    root: Literal["asserted", "inferred", "curated"]
    """
    asserted = declared by an authorized source; inferred = derived from telemetry or similarity; curated = accepted, overridden or locked by a domain steward.
    """


class PersonId(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:person:[a-z0-9._/=-]+$",
        ),
    ]
    """
    Pseudonymous principal reference. Canonical ID (canonical_id.schema.json) whose type segment is 'person'.
    """


class DomainId(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:domain:[a-z0-9._/=-]+$",
        ),
    ]
    """
    Owning domain; authorization scope anchor. Canonical ID (canonical_id.schema.json) whose type segment is 'domain'.
    """


class ConnectorVersion(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(max_length=64)] = None


class InferenceVersion(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(max_length=64)] = None
    """
    Version of the inference rule or model when method is inferred.
    """


class Provenance(BaseModel):
    """
    Where an edge or alias came from.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    method: Literal[
        "trace_observation",
        "observed_access",
        "declared",
        "embedding_similarity",
        "steward_curation",
        "import",
        "unknown",
    ]
    source_id: Token
    """
    Connector or source that produced the observation.
    """
    connector_version: ConnectorVersion | None = None
    inference_version: InferenceVersion | None = None
    """
    Version of the inference rule or model when method is inferred.
    """
    recorded_at: Timestamp


class Validity(BaseModel):
    """
    Validity interval. valid_to null means open-ended. Python validator validate_validity_interval enforces valid_from < valid_to.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    valid_from: Timestamp
    valid_to: Timestamp | None = None


class Reason(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(max_length=2000, min_length=1)] = None


class Lock(BaseModel):
    """
    Steward lock. Locks change presented lineage, never retained observations; re-inference must respect them. A lock (locked=true) requires reason, expiry and actor. Python validator validate_lock_expiry_after_decision enforces expiry later than the decision time.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    locked: StrictBool
    reason: Reason | None = None
    expiry: Timestamp | None = None
    actor: PersonId | None = None


class OverrideId(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:edge_override:[a-z0-9._/=-]+$",
        ),
    ] = None
    """
    Override document that produced this state. Canonical ID (canonical_id.schema.json) whose type segment is 'edge_override'.
    """


class Curation(BaseModel):
    """
    Latest steward decision on an edge (full history lives in the audit log).
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    decision: Literal["accepted", "rejected", "overridden"]
    decided_by: PersonId
    decided_at: Timestamp
    reason: Annotated[StrictStr, Field(max_length=2000, min_length=1)]
    override_id: OverrideId | None = None
    review_item_id: EvidenceId | None = None


class Tag(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(pattern="^[a-z0-9][a-z0-9._-]{0,62}$")]
    """
    Lowercase label token used for grouping and filtering catalog entities.
    """


class Tags(RootModel[list[Tag]]):
    """
    Free-form lowercase labels; at most 32, no duplicates.
    """

    root: Annotated[list[Tag], Field(max_length=32, validate_default=True)] = []
    """
    Free-form lowercase labels; at most 32, no duplicates.
    """


class Capability(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(
            max_length=128,
            pattern="^[a-z][a-z0-9_]{0,31}(\\.[a-z][a-z0-9_]{0,31}){0,3}$",
        ),
    ]
    """
    Dot-namespaced capability token such as document.summarize (one to four segments). Open-ended: readers must tolerate unknown values. There is no closed taxonomy.
    """


class Capabilities(RootModel[list[Capability]]):
    """
    Declared capabilities; at most 64, no duplicates.
    """

    root: Annotated[list[Capability], Field(max_length=64, validate_default=True)] = []
    """
    Declared capabilities; at most 64, no duplicates.
    """


class Environment(
    RootModel[Literal["production", "staging", "development", "test", "sandbox", "unknown"]]
):
    root: Literal["production", "staging", "development", "test", "sandbox", "unknown"] = "unknown"
    """
    Deployment environment; the same vocabulary as TelemetryEvent.environment.
    """


class SensitivityCategory(
    RootModel[
        Literal[
            "pii",
            "phi",
            "cui",
            "pci",
            "financial",
            "biometric",
            "credentials",
            "export_controlled",
            "legal_privileged",
            "other",
        ]
    ]
):
    root: Literal[
        "pii",
        "phi",
        "cui",
        "pci",
        "financial",
        "biometric",
        "credentials",
        "export_controlled",
        "legal_privileged",
        "other",
    ]
    """
    Kind of sensitive data a data asset holds; sits beside classification, not instead of it. Open-ended: readers must tolerate unknown values.
    """


class ExternalLabel(BaseModel):
    """
    A label a customer's own catalog (Microsoft Purview, Databricks Unity Catalog) or an operator applied to a data asset, copied by reference: identifiers and names only, never the asset's content. Precedence when NeuroSphere derives a sensitivity or classification (owner decision GD-11): a steward-curated value (locked) wins over a customer label, and a customer label wins over a NeuroSphere inference. A label never overrides a locked steward value; PRP-120 implements the rule.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    system: Literal["purview", "unity_catalog", "manual"]
    """
    Where the label came from. Open-ended: readers must tolerate unknown values.
    """
    label_kind: Literal["sensitivity_label", "classification", "tag"]
    label_id: Annotated[StrictStr, Field(max_length=256, min_length=1)]
    """
    Identifier of the label in the source system.
    """
    label_name: Annotated[StrictStr, Field(max_length=256, min_length=1)]
    """
    Display name of the label in the source system.
    """
    source_asset_ref: ExternalAssetRef | None = None
    """
    Reference to the asset in the source system; a pointer, never fetched.
    """
    observed_at: Timestamp


class AgentVersionApprovalState(
    RootModel[Literal["not_required", "pending", "approved", "rejected", "suspended"]]
):
    root: Annotated[
        Literal["not_required", "pending", "approved", "rejected", "suspended"],
        Field(title="AgentVersionApprovalState"),
    ]
    """
    Approval state of an agent version. Open-ended: readers must tolerate unknown values.
    """


class IntentId(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(pattern="^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"),
    ] = None
    """
    Action intent that made the decision (lowercase UUID).
    """


class AuditId(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(pattern="^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"),
    ] = None
    """
    Audit record of the decision (lowercase UUID).
    """


class PolicyId(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(pattern="^[a-z0-9][a-z0-9._-]{0,63}$")] = None
    """
    Governance policy that required the approval.
    """


class PolicyVersion(RootModel[StrictInt]):
    root: Annotated[StrictInt, Field(ge=1)] = None


class ReasonCode(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(pattern="^[a-z][a-z0-9_]{0,63}$")] = None
    """
    Machine reason code in snake_case, never free text.
    """


class AgentVersionApproval(BaseModel):
    """
    Approval record of one agent version (PRP-99). Null on AgentVersion means no approval was recorded.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    state: AgentVersionApprovalState
    requested_at: Timestamp | None = None
    decided_at: Timestamp | None = None
    decided_by: PersonId | None = None
    intent_id: IntentId | None = None
    """
    Action intent that made the decision (lowercase UUID).
    """
    audit_id: AuditId | None = None
    """
    Audit record of the decision (lowercase UUID).
    """
    policy_id: PolicyId | None = None
    """
    Governance policy that required the approval.
    """
    policy_version: PolicyVersion | None = None
    reason_code: ReasonCode | None = None
    """
    Machine reason code in snake_case, never free text.
    """


class SensitivityCategories(RootModel[list[SensitivityCategory]]):
    """
    Sensitivity categories of a data asset; empty when none are declared or not yet assessed.
    """

    root: Annotated[list[SensitivityCategory], Field(max_length=10, validate_default=True)] = []
    """
    Sensitivity categories of a data asset; empty when none are declared or not yet assessed.
    """


class ResidencyGeography(
    RootModel[
        Literal[
            "eu_eea",
            "uk",
            "switzerland",
            "united_states",
            "canada",
            "asia_pacific",
            "latin_america",
            "middle_east_africa",
            "other",
        ]
    ]
):
    root: Literal[
        "eu_eea",
        "uk",
        "switzerland",
        "united_states",
        "canada",
        "asia_pacific",
        "latin_america",
        "middle_east_africa",
        "other",
    ]
    """
    Coarse geography of the data's authoritative copy; complements residency_region. Open-ended: readers must tolerate unknown values.
    """


class Semver(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(
            max_length=128,
            pattern="^(0|[1-9]\\d*)\\.(0|[1-9]\\d*)\\.(0|[1-9]\\d*)(?:-((?:0|[1-9]\\d*|\\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\\.(?:0|[1-9]\\d*|\\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?(?:\\+([0-9a-zA-Z-]+(?:\\.[0-9a-zA-Z-]+)*))?$",
        ),
    ]
    """
    Semantic Version 2.0.0 string (semver.org reference expression).
    """
