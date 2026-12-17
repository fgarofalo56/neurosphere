"""The retention policy as inline JSON text (issue 560): same fail-closed rules as the file."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from neurosphere_core.lifecycle import UNSET
from neurosphere_core.lifecycle.policy import load_policy_source
from neurosphere_core.lifecycle.settings import LifecycleSettings

from .lifecycle_helpers import POLICY_RAW


def test_neither_source_is_unset() -> None:
    assert load_policy_source(None, None) == UNSET
    assert load_policy_source("", "  ") == UNSET


def test_inline_text_is_loaded() -> None:
    state = load_policy_source(None, json.dumps(POLICY_RAW))
    assert state.status == "set"
    assert state.policy is not None
    assert state.policy.policy_version == "records-2026-1"


def test_a_file_alone_still_loads(tmp_path: Path) -> None:
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(POLICY_RAW), encoding="utf-8")
    assert load_policy_source(path, None).status == "set"
    assert load_policy_source(path, "  ").status == "set"


def test_both_sources_are_ambiguous_and_load_as_unset(tmp_path: Path) -> None:
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(POLICY_RAW), encoding="utf-8")
    state = load_policy_source(path, json.dumps(POLICY_RAW))
    assert (state.status, state.problem, state.policy) == ("unset", "ambiguous", None)
    assert state.bodies_retained is False


@pytest.mark.parametrize("text", ["{not json", "[]", '"a string"', "7", '{"policy_version": "x"}'])
def test_bad_inline_text_is_invalid_never_a_default(text: str) -> None:
    state = load_policy_source(None, text)
    assert (state.status, state.problem, state.policy) == ("unset", "invalid", None)


def test_the_opt_in_is_still_required_inline() -> None:
    raw = {**POLICY_RAW, "retain_prompt_response_bodies": False}
    state = load_policy_source(None, json.dumps(raw))
    assert state.status == "set"
    assert state.bodies_retained is False


def test_settings_read_the_inline_policy_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NS_LIFECYCLE_POLICY_FILE", raising=False)
    monkeypatch.delenv("NS_LIFECYCLE_POLICY_JSON", raising=False)
    assert LifecycleSettings().retention_policy() == UNSET
    monkeypatch.setenv("NS_LIFECYCLE_POLICY_JSON", json.dumps(POLICY_RAW))
    assert LifecycleSettings().retention_policy().status == "set"
