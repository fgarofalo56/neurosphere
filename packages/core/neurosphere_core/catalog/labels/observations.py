"""What a label connector observed in one run (PRP-120).

Cloud-neutral: a Purview connector (PRP-120), a Unity Catalog connector (PRP-121) or a Fabric
OneLake catalog connector (issue 585) emit these records and nothing else. Only identifiers and
names are carried (never asset content, a description, an owner or a token): the fields are
bounded and typed.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr

__all__ = [
    "MAX_ASSETS_PER_RUN",
    "MAX_LINEAGE_PER_RUN",
    "AssetObservation",
    "LabelKind",
    "LabelRun",
    "LabelSystem",
    "LabelValue",
    "LineageObservation",
]

LabelSystem = Literal["purview", "unity_catalog", "manual"]
LabelKind = Literal["sensitivity_label", "classification", "tag"]
MAX_ASSETS_PER_RUN: Final = 5000
MAX_LINEAGE_PER_RUN: Final = 5000

_Text = Annotated[StrictStr, Field(min_length=1, max_length=256)]
_Ref = Annotated[StrictStr, Field(min_length=1, max_length=1024)]


class LabelValue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    label_kind: LabelKind
    label_id: _Text
    label_name: _Text


class AssetObservation(BaseModel):
    """One catalog asset with the labels it carried in the source system."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: The source system's own asset identifier, already normalised.
    asset_ref: _Ref
    #: Source-side handle used only to pair lineage ends (never stored).
    source_key: _Text | None = None
    labels: tuple[LabelValue, ...] = ()


class LineageObservation(BaseModel):
    """Data flows from ``from_ref`` to ``to_ref`` (both normalised asset references)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    from_ref: _Ref
    to_ref: _Ref
    evidence: _Text | None = None


class LabelRun(BaseModel):
    """Everything one run observed, plus how much of the source it could read.

    ``labels_complete`` is True only when the whole asset listing was read to its end: only then
    may the projection remove a label from an asset that is absent from the listing.
    ``lineage_complete`` is the same for lineage and gates ending an edge.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    system: LabelSystem
    observed_at: datetime
    assets: tuple[AssetObservation, ...] = ()
    lineage: tuple[LineageObservation, ...] = ()
    labels_complete: StrictBool = False
    lineage_complete: StrictBool = False
    unmatched_assets: Annotated[int, Field(ge=0)] = 0
    """Source assets that matched no in-scope grounding source: counted, never created."""
    reason: Annotated[StrictStr | None, Field(max_length=64)] = None
