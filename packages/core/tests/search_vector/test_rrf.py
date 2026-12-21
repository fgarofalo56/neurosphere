"""Reciprocal rank fusion: documented constant, determinism, id tie-break."""

from __future__ import annotations

from neurosphere_core.search.vector import RRF_K, rrf_fuse


def test_constant_is_ours_and_documented() -> None:
    assert RRF_K == 60


def test_scores_follow_the_formula() -> None:
    fused = dict(rrf_fuse([["a", "b"], ["b", "c"]]))
    assert fused["a"] == round(1 / 61, 9)
    assert fused["b"] == round(1 / 62 + 1 / 61, 9)
    assert fused["c"] == round(1 / 62, 9)


def test_agreement_beats_a_single_top_rank() -> None:
    order = [i for i, _ in rrf_fuse([["a", "b"], ["b", "c"]])]
    assert order == ["b", "a", "c"]


def test_ties_break_by_canonical_id_ascending() -> None:
    order = [i for i, _ in rrf_fuse([["z", "a"], ["a", "z"]])]
    assert order == ["a", "z"]
    assert [i for i, _ in rrf_fuse([["m"], ["b"]])] == ["b", "m"]


def test_input_order_of_lists_does_not_matter() -> None:
    one = rrf_fuse([["a", "b", "c"], ["c", "d"]])
    two = rrf_fuse([["c", "d"], ["a", "b", "c"]])
    assert one == two


def test_duplicate_ids_count_once_per_list() -> None:
    assert rrf_fuse([["a", "a", "b"]]) == rrf_fuse([["a", "b"]])
