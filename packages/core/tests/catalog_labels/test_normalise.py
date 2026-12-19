"""Reference normalisation: exact match after case and slash folding, credentials refused."""

from __future__ import annotations

import pytest
from neurosphere_core.catalog.labels import normalise_asset_ref


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "https://Acct.Blob.core.windows.net/data/Raw/",
            "https://acct.blob.core.windows.net/data/Raw",
        ),
        ("/Subscriptions/S1/resourceGroups/Rg/", "/subscriptions/s1/resourcegroups/rg"),
        ("  plain-name  ", "plain-name"),
    ],
)
def test_normalised_forms(raw: str, expected: str) -> None:
    assert normalise_asset_ref("purview", raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "https://acct.blob.core.windows.net/data?sig=abc",
        "https://user:pw@host.example/data",
        "https://host.example/a#frag",
        "bad\x00ref",
        "x" * 1025,
    ],
)
def test_refused_references(raw: str) -> None:
    assert normalise_asset_ref("purview", raw) is None


def test_none_and_unknown_system() -> None:
    assert normalise_asset_ref("purview", None) is None
    assert normalise_asset_ref("somewhere", "A/") == "A"


def test_both_sides_meet() -> None:
    a = normalise_asset_ref("purview", "https://ACCT.blob.core.windows.net/c/p/")
    b = normalise_asset_ref("unity_catalog", "https://acct.blob.core.windows.net/c/p")
    assert a == b
