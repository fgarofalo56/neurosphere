"""The pure embedding signal; the matcher itself is unchanged with the provider off."""

from __future__ import annotations

from neurosphere_core.recommendations.matching import DEFAULT_WEIGHTS, SIGNAL_NAMES
from neurosphere_core.recommendations.matching.embedding_signal import embedding_signal


def test_no_vector_leg_is_unobserved_never_zero() -> None:
    sv = embedding_signal("a", None)
    assert sv.value is None
    assert sv.detail_code == "embedding_unavailable"


def test_hit_and_miss() -> None:
    scores = {"a": 0.8, "b": None}
    assert embedding_signal("a", scores).value == 0.8
    assert embedding_signal("b", scores).value == 0.0
    assert embedding_signal("c", scores).value == 0.0
    assert embedding_signal("a", {"a": 1.7}).value == 1.0


def test_matcher_defaults_are_unchanged_while_the_provider_is_off() -> None:
    assert "embedding" not in SIGNAL_NAMES
    assert "embedding" not in DEFAULT_WEIGHTS
