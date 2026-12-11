"""PRP-87 item 2: the composition snapshot (no Azure behaviour change through the API refactor).

Every profile is composed from the real builders over the fake Cosmos client and recorded by
``recorder.py`` (see its docstring for what is recorded and why class identity is
``<top-level package>:<qualname>``). The result must equal the committed golden byte for byte.

* Compare (default): a mismatch fails with a unified diff.
* Regenerate: ``NS_SNAPSHOT_REGEN=1 uv run pytest services/api/tests/composition_snapshot``
  rewrites the goldens. Do that ONLY when a snapshot change is intended; the goldens were
  captured from the pre-refactor code (PRP-87 item 2) and must stay identical through items 3-7.
"""

from __future__ import annotations

import difflib
import json
import os
from pathlib import Path
from typing import Any

import pytest
from neurosphere_api.runtime.builders import BuildContext, BuilderSpec, SharedKey, default_builders

from .profiles import PROFILES
from .recorder import Profile, record_profile

GOLDEN_DIR = Path(__file__).parent / "goldens"
REGEN_ENV = "NS_SNAPSHOT_REGEN"
_MAX_DIFF_LINES = 120

_BY_NAME = {profile.name: profile for profile in PROFILES}
_MINIMAL = _BY_NAME["commercial_minimal"]


def render(document: dict[str, Any]) -> str:
    """Stable text form: sorted keys, two-space indent, trailing newline."""
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def golden_path(profile: Profile) -> Path:
    return GOLDEN_DIR / f"{profile.name}.json"


def diff_against_golden(profile: Profile, document: dict[str, Any]) -> str:
    """The unified diff of ``document`` against the profile's golden; empty when identical."""
    path = golden_path(profile)
    expected = path.read_text(encoding="utf-8") if path.exists() else ""
    actual = render(document)
    if expected == actual:
        return ""
    lines = list(
        difflib.unified_diff(
            expected.splitlines(),
            actual.splitlines(),
            fromfile=f"golden/{path.name}",
            tofile="composed",
            lineterm="",
        )
    )
    if len(lines) > _MAX_DIFF_LINES:
        lines = [*lines[:_MAX_DIFF_LINES], f"... {len(lines) - _MAX_DIFF_LINES} more diff lines"]
    return "\n".join(lines)


@pytest.mark.parametrize("profile", PROFILES, ids=lambda profile: profile.name)
def test_composition_matches_golden(profile: Profile, monkeypatch: pytest.MonkeyPatch) -> None:
    regenerate = os.environ.get(REGEN_ENV) == "1"  # read before the recorder clears NS_*
    document = record_profile(profile, monkeypatch)
    if regenerate:
        GOLDEN_DIR.mkdir(exist_ok=True)
        golden_path(profile).write_text(render(document), encoding="utf-8", newline="\n")
        return
    assert golden_path(profile).exists(), f"no golden; run with {REGEN_ENV}=1 to create it"
    difference = diff_against_golden(profile, document)
    assert not difference, (
        f"composition changed for profile {profile.name} (intended? regenerate with "
        f"{REGEN_ENV}=1):\n{difference}"
    )


def test_recording_is_deterministic_within_a_process(monkeypatch: pytest.MonkeyPatch) -> None:
    first = render(record_profile(_MINIMAL, monkeypatch))
    second = render(record_profile(_MINIMAL, monkeypatch))
    assert first == second


# -- the snapshot bites ---------------------------------------------------------------------


class _Impostor:
    """A class no builder installs."""


def _with_extra(*extra: BuilderSpec) -> tuple[BuilderSpec, ...]:
    return (*default_builders(), *extra)


def _mismatch(extra: BuilderSpec, monkeypatch: pytest.MonkeyPatch) -> str:
    document = record_profile(_MINIMAL, monkeypatch, builders=_with_extra(extra))
    return diff_against_golden(_MINIMAL, document)


def test_a_builder_installing_a_different_class_on_state_fails_the_comparison(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def swap(ctx: BuildContext) -> None:
        ctx.app.state.catalog_repository = _Impostor()

    difference = _mismatch(BuilderSpec("impostor-state", (), swap), monkeypatch)
    assert "composition_snapshot:_Impostor" in difference
    assert "CosmosCatalogRepository" in difference


def test_a_builder_publishing_a_different_shared_object_fails_the_comparison(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def publish(ctx: BuildContext) -> None:
        ctx.publish(SharedKey("snapshot_probe"), _Impostor())

    difference = _mismatch(BuilderSpec("impostor-shared", (), publish), monkeypatch)
    assert "snapshot_probe" in difference
    assert "composition_snapshot:_Impostor" in difference


def test_an_extra_client_construction_fails_the_comparison(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def construct(ctx: BuildContext) -> None:
        from azure.identity.aio import DefaultAzureCredential

        ctx.lifetime.register(DefaultAzureCredential())

    difference = _mismatch(BuilderSpec("extra-credential", (), construct), monkeypatch)
    assert '"DefaultAzureCredential.aio"' in difference


def test_a_changed_builder_order_fails_the_comparison(monkeypatch: pytest.MonkeyPatch) -> None:
    builders = list(default_builders())
    builders[1], builders[2] = builders[2], builders[1]
    document = record_profile(_MINIMAL, monkeypatch, builders=tuple(builders))
    golden = json.loads(golden_path(_MINIMAL).read_text(encoding="utf-8"))
    assert document["builders"] != golden["builders"]
    assert diff_against_golden(_MINIMAL, document)


# -- credentials and providers are opaque ---------------------------------------------------


class _StubCredential:
    """Ends in ``Credential``: the walk treats it as a leaf."""

    def __init__(self) -> None:
        self.chain = [_Impostor()]


class _XTokenProvider:
    def __init__(self, credential: _StubCredential) -> None:
        self.credential = credential


class _Holder:
    def __init__(self, inner: object) -> None:
        self.inner = inner


def _probe_reaches(inner: object, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    def install(ctx: BuildContext) -> None:
        ctx.app.state.credential_probe = _Holder(inner)

    document = record_profile(
        _MINIMAL, monkeypatch, builders=_with_extra(BuilderSpec("credential-probe", (), install))
    )
    return document["state"]["credential_probe"]


def test_a_credential_and_a_token_provider_around_it_record_the_same_reaches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    direct = _probe_reaches(_StubCredential(), monkeypatch)
    wrapped = _probe_reaches(_XTokenProvider(_StubCredential()), monkeypatch)
    assert direct == wrapped
    assert direct["reaches"] == ["<credential>"]
