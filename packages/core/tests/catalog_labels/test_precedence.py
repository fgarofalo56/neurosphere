"""GD-11 precedence: curated value, then customer label, then inference, then unassessed."""

from __future__ import annotations

import random

from neurosphere_core.catalog.labels import InferredSensitivity, effective_sensitivity

from .labels_support import labelled, mapping

LABEL = ("purview", "classification", "finance-pii")
MAP = mapping([("classification", "finance-pii", ["pii", "financial"], "confidential")])


def test_unassessed_is_null_not_empty() -> None:
    value = effective_sensitivity(labelled("x"), [MAP])
    assert value.categories is None
    assert value.classification is None
    assert value.source is None


def test_mapped_label_applies_with_its_source() -> None:
    value = effective_sensitivity(labelled("x", [LABEL]), [MAP])
    assert value.categories == frozenset({"pii", "financial"})
    assert value.categories_source == "customer_label"
    assert value.classification == "confidential"
    assert value.classification_source == "customer_label"
    assert value.contains_personal_data is True


def test_steward_value_wins_whole_and_reports_the_overridden_label() -> None:
    asset = labelled("x", [LABEL], sensitivity_categories=["financial"], classification="internal")
    value = effective_sensitivity(asset, [MAP])
    assert value.categories == frozenset({"financial"})
    assert value.categories_source == "curated"
    assert value.classification == "internal"
    assert value.classification_source == "curated"
    assert value.overridden_labels == ("purview:classification:finance-pii",)
    # Clearing the steward value lets the label apply on the next read.
    cleared = effective_sensitivity(labelled("x", [LABEL]), [MAP])
    assert cleared.categories == frozenset({"pii", "financial"})
    assert cleared.categories_source == "customer_label"


def test_unmapped_label_is_listed_never_guessed() -> None:
    value = effective_sensitivity(labelled("x", [("purview", "tag", "mystery")]), [MAP])
    assert value.categories is None
    assert value.unmapped_labels == ("purview:tag:mystery",)


def test_other_domain_mapping_does_not_apply() -> None:
    other = mapping([("classification", "finance-pii", ["pii"], None)], domain="b")
    assert effective_sensitivity(labelled("x", [LABEL]), [other]).categories is None


def test_union_across_systems_and_most_restrictive_classification() -> None:
    unity = mapping(
        [("tag", "gold", ["cui"], "restricted")], system="unity_catalog", mapping_id="m2"
    )
    asset = labelled("x", [LABEL, ("unity_catalog", "tag", "gold")])
    value = effective_sensitivity(asset, [MAP, unity])
    assert value.categories == frozenset({"pii", "financial", "cui"})
    assert value.classification == "restricted"


def test_inference_is_the_last_tier_and_never_beaten_by_no_label() -> None:
    inferred = InferredSensitivity(frozenset({"phi"}), "restricted")
    no_label = effective_sensitivity(labelled("x"), [], inferred)
    assert no_label.categories == frozenset({"phi"})
    assert no_label.categories_source == "inferred"
    assert no_label.classification == "restricted"
    # A mapped label beats inference (GD-11).
    with_label = effective_sensitivity(labelled("x", [LABEL]), [MAP], inferred)
    assert with_label.categories_source == "customer_label"
    # An inferred category never turns into "contains personal data".
    pii = effective_sensitivity(labelled("x"), [], InferredSensitivity(frozenset({"pii"})))
    assert pii.contains_personal_data is None


def test_no_label_read_is_never_lower_than_own_value() -> None:
    """Property: removing every label (connector off) never lowers curated or inferred values."""
    rng = random.Random(7)  # noqa: S311 - deterministic test data
    order = ["public", "internal", "confidential", "restricted"]
    for _ in range(60):
        cats = rng.sample(["pii", "phi", "cui", "pci", "financial"], rng.randint(0, 3))
        cls = rng.choice([*order, "unknown"])
        inf = InferredSensitivity(
            frozenset(rng.sample(["pii", "phi"], rng.randint(0, 2))), rng.choice(order)
        )
        base = labelled("x", sensitivity_categories=cats, classification=cls)
        value = effective_sensitivity(base, [MAP], inf)
        if cats:
            assert value.categories == frozenset(cats)
        elif inf.categories:
            assert value.categories == inf.categories
        else:
            assert value.categories is None
        if cls != "unknown":
            assert value.classification == cls
        else:
            assert value.classification == inf.classification
