"""Request and response models of ``POST /catalog/access/could`` (PRP-119 item 4).

API-local on purpose (not contracts). Class names are prefixed ``Could`` and stay stable because
FastAPI publishes them as ``openapi.json`` components. Requests forbid extra fields and have NO
customer, cloud or domain-scope field: the scope comes only from the server identity, and
``domain_ids`` narrows within it.
"""

from __future__ import annotations

from typing import Annotated, Literal

from neurosphere_contracts.catalog.v1.common import SensitivityCategory
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, field_validator

from neurosphere_api.catalog.access.models import AccessLabelCoverage

__all__ = [
    "MAX_REQUEST_ASSET_IDS",
    "CouldAssetView",
    "CouldBoundView",
    "CouldBudgetIn",
    "CouldCoverageView",
    "CouldRequest",
    "CouldResponse",
    "CouldRowView",
]

MAX_REQUEST_ASSET_IDS = 500
_MAX_TOKEN = 512

CouldReason = Literal["max_assets", "max_rows", "max_edges", "timeout_ms"]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Response(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CouldBudgetIn(_Request):
    """Optional budget. Every value can only LOWER the fixed server ceiling, never raise it."""

    timeout_ms: Annotated[StrictInt | None, Field(ge=1, le=30000)] = None
    max_assets: Annotated[StrictInt | None, Field(ge=1, le=5000)] = None
    max_rows: Annotated[StrictInt | None, Field(ge=1, le=5000)] = None


class CouldRequest(_Request):
    """Which data assets, and which entitlements count. Filters combine with AND."""

    asset_ids: list[Annotated[StrictStr, Field(max_length=_MAX_TOKEN)]] = Field(
        default_factory=list, max_length=MAX_REQUEST_ASSET_IDS
    )
    sensitivity_categories: list[StrictStr] | None = Field(default=None, max_length=20)
    classifications: list[Annotated[StrictStr, Field(max_length=64)]] | None = Field(
        default=None, max_length=50
    )
    domain_ids: list[Annotated[StrictStr, Field(max_length=_MAX_TOKEN)]] | None = Field(
        default=None, max_length=100
    )
    min_access: Literal["read", "write", "admin"] = "read"
    plane: Literal["control", "data", "any"] = "any"
    include_unassessed: StrictBool = False
    did_window_days: Annotated[StrictInt, Field(ge=1, le=365)] = 30
    budget: CouldBudgetIn | None = None

    @field_validator("sensitivity_categories")
    @classmethod
    def _known_categories(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return [SensitivityCategory.model_validate(v).root for v in value]


class CouldAssetView(_Response):
    id: str
    display_name: str
    domain_id: str | None
    classification: str | None
    residency_region: str | None
    contains_personal_data: bool | None
    sensitivity_categories: list[str] | None
    sensitivity_source: str | None = None
    overridden_labels: list[str] = Field(default_factory=list)


class CouldRowView(_Response):
    asset_id: str
    asset_name: str
    sensitivity_source: str | None
    subject_id: str
    subject_type: str
    subject_name: str
    subject_domain_id: str | None
    identity_id: str
    identity_name: str
    identity_kind: str
    identity_collection: str
    runs_as_edge_id: str
    entitled_to_edge_id: str
    grant_kind: str
    role_or_permission: str
    access: Literal["read", "write", "admin"]
    plane: Literal["control", "data"]
    scope_ref: str | None
    source: str
    first_observed: str
    last_observed: str
    did: bool | None
    did_modes: list[str]
    evidence_ids: list[str]


class CouldBoundView(_Response):
    max_assets: int
    max_rows: int
    timeout_ms: int


class CouldCoverageView(_Response):
    """Never read as complete: ``state`` is ``partial`` at best (see ``data_plane_statement``)."""

    state: Literal["partial", "not_collected"]
    identities_by_state: dict[str, int]
    subjects_without_identity: int | None
    subjects_checked: int
    subjects_check_truncated: bool
    planes_collected: list[str]
    oldest_collected_at: str | None
    newest_collected_at: str | None
    data_plane_statement: str


class CouldResponse(_Response):
    rows: list[CouldRowView]
    assets: list[CouldAssetView]
    unassessed_assets: list[CouldAssetView] | None
    unassessed_count: int | None
    truncated: bool
    truncated_reason: CouldReason | None
    assets_scanned: int
    bound: CouldBoundView
    coverage: CouldCoverageView
    label_coverage: AccessLabelCoverage | None
