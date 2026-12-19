"""The one precedence rule for sensitivity (owner decision GD-11, PRP-120 clarifications 1-3).

Per value (categories and classification are decided separately):

1. curated: the asset's own declared value wins whole (non-empty ``sensitivity_categories``;
   ``classification`` other than ``unknown``). Connectors never write these fields, and a steward
   clears them to let labels apply.
2. customer label: the union of the categories of the asset's ``external_labels`` that a
   published mapping maps, across systems; the most restrictive mapped classification.
3. inferred: what the ``InferredSensitivityReader`` port says (empty by default).
4. unassessed: ``None``, never an empty set read as "no sensitivity".

A label with no mapping is listed in ``unmapped_labels`` and never guessed. Reading no label
(connector off, partial, failed) leaves tiers 1 and 3 untouched, so a missing label can never
lower the answer below NeuroSphere's own value. ``overridden_labels`` lists mapped labels that a
curated value shadowed.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from neurosphere_core.catalog.labels.ports import InferredSensitivity

if TYPE_CHECKING:
    from neurosphere_contracts.catalog.v1.grounding_source import GroundingSource
    from neurosphere_contracts.catalog.v1.label_mapping import LabelMapping

__all__ = [
    "CLASSIFICATION_ORDER",
    "EffectiveSensitivity",
    "SensitivitySource",
    "effective_sensitivity",
    "label_key",
]

SensitivitySource = Literal["curated", "customer_label", "inferred"]
#: Least to most restrictive. ``unknown`` is never a value, only "not assessed".
CLASSIFICATION_ORDER: Final = ("public", "internal", "confidential", "restricted")


@dataclass(frozen=True)
class EffectiveSensitivity:
    """The sensitivity of an asset as the engine reads it. ``None`` means unassessed."""

    categories: frozenset[str] | None
    contains_personal_data: bool | None
    classification: str | None = None
    categories_source: SensitivitySource | None = None
    classification_source: SensitivitySource | None = None
    overridden_labels: tuple[str, ...] = ()
    unmapped_labels: tuple[str, ...] = ()

    @property
    def source(self) -> SensitivitySource | None:
        """The source the row shows: that of the categories, else of the classification."""
        return self.categories_source or self.classification_source


def label_key(system: str, label_kind: str, label_id: str) -> str:
    return f"{system}:{label_kind}:{label_id}"


def _root(value: object) -> object:
    while hasattr(value, "root"):
        value = value.root  # type: ignore[attr-defined]
    return value


def _index(
    mappings: Iterable[LabelMapping], domain: str | None
) -> dict[str, tuple[frozenset[str], str | None]]:
    """(system, kind, id) -> (categories, classification) of the mappings of ``domain``."""
    out: dict[str, tuple[frozenset[str], str | None]] = {}
    for mapping in mappings:
        if domain is None or str(_root(mapping.domain_id)) != domain:
            continue
        for entry in mapping.entries:
            cats = frozenset(str(_root(c)) for c in entry.sensitivity_categories)
            cls = None if entry.classification is None else str(_root(entry.classification))
            key = label_key(mapping.system, entry.label_kind, entry.label_id)
            if key in out:  # two documents map one label: union, most restrictive
                old_cats, old_cls = out[key]
                cats, cls = old_cats | cats, _most_restrictive([old_cls, cls])
            out[key] = (cats, cls)
    return out


def _most_restrictive(values: Iterable[str | None]) -> str | None:
    ranked = [v for v in values if v in CLASSIFICATION_ORDER]
    return max(ranked, key=CLASSIFICATION_ORDER.index) if ranked else None


def effective_sensitivity(
    asset: GroundingSource,
    mappings: Sequence[LabelMapping] = (),
    inferred: InferredSensitivity | None = None,
) -> EffectiveSensitivity:
    """Apply the precedence rule to one asset. Pure: no I/O, no clock."""
    declared = asset.sensitivity_categories
    own = frozenset(str(_root(c)) for c in declared.root) if declared is not None else frozenset()
    own_class = str(_root(asset.classification)) if asset.classification is not None else "unknown"
    domain = str(_root(asset.domain_id)) if asset.domain_id is not None else None
    index = _index(mappings, domain)

    mapped_cats: set[str] = set()
    mapped_classes: list[str | None] = []
    mapped_labels: list[str] = []
    unmapped: list[str] = []
    for label in asset.external_labels or []:
        key = label_key(label.system, label.label_kind, label.label_id)
        hit = index.get(key)
        if hit is None:
            unmapped.append(key)
            continue
        mapped_labels.append(key)
        mapped_cats |= hit[0]
        mapped_classes.append(hit[1])
    label_class = _most_restrictive(mapped_classes)

    categories: frozenset[str] | None
    cat_source: SensitivitySource | None
    if own:
        categories, cat_source = own, "curated"
    elif mapped_cats:
        categories, cat_source = frozenset(mapped_cats), "customer_label"
    elif inferred is not None and inferred.categories:
        categories, cat_source = frozenset(inferred.categories), "inferred"
    else:
        categories, cat_source = None, None

    classification: str | None
    cls_source: SensitivitySource | None
    if own_class in CLASSIFICATION_ORDER:
        classification, cls_source = own_class, "curated"
    elif label_class is not None:
        classification, cls_source = label_class, "customer_label"
    elif inferred is not None and inferred.classification in CLASSIFICATION_ORDER:
        classification, cls_source = inferred.classification, "inferred"
    else:
        classification, cls_source = None, None

    # Mapped labels that a curated value shadowed (reported, never applied).
    overridden = (
        tuple(sorted(set(mapped_labels))) if own or own_class in CLASSIFICATION_ORDER else ()
    )
    personal = asset.contains_personal_data
    if (
        personal is None
        and categories is not None
        and "pii" in categories
        and cat_source != "inferred"
    ):
        personal = (
            True  # a declared or labelled PII asset holds personal data; never inferred False
        )
    return EffectiveSensitivity(
        categories=categories,
        contains_personal_data=personal,
        classification=classification,
        categories_source=cat_source,
        classification_source=cls_source,
        overridden_labels=overridden,
        unmapped_labels=tuple(sorted(set(unmapped))),
    )
