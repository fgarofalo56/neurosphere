"""Output naming, no-overwrite, spawn-rate overrides and locust artifact paths (offline)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from profiles.definitions import resolve_run

from . import run_ingest_e2e as cli
from .capture_runner import with_spawn_rate
from .evidence import reserve_path, slugify

LOOPBACK = "http://127.0.0.1:8000"


def test_slugify() -> None:
    assert slugify("Local Compose / WC=1") == "local-compose-wc-1"
    assert slugify(None) == "" and slugify("***") == ""
    assert len(slugify("x" * 100)) == 40


def test_reserve_path_never_overwrites(tmp_path: Path) -> None:
    first = reserve_path(tmp_path, "ingest-e2e-d-p")
    first.write_text("keep", encoding="utf-8")
    second = reserve_path(tmp_path, "ingest-e2e-d-p")
    third = reserve_path(tmp_path, "ingest-e2e-d-p")
    assert [first.name, second.name, third.name] == [
        "ingest-e2e-d-p.json",
        "ingest-e2e-d-p-2.json",
        "ingest-e2e-d-p-3.json",
    ]
    assert first.read_text(encoding="utf-8") == "keep"


def test_evidence_stem_carries_label_and_suffix() -> None:
    args = cli.build_parser().parse_args(
        ["pilot-1k", "--host", LOOPBACK, "--environment-label", "Local Compose WC1"]
    )
    profile = cli.INGEST_PROFILES["pilot-1k"]
    assert cli.evidence_stem(args, profile, "2026-12-06") == (
        "ingest-e2e-2026-12-06-pilot-1k-local-compose-wc1"
    )
    args.out_suffix = "baseline match"
    stem = cli.evidence_stem(args, profile, "2026-12-06")
    assert stem.endswith("-local-compose-wc1-baseline-match")


def test_with_spawn_rate_rewrites_only_the_r_flag() -> None:
    command = ["uv", "-u", "20", "-r", "20", "-t", "60s"]
    assert with_spawn_rate(command, None) == command
    assert with_spawn_rate(command, 5) == ["uv", "-u", "20", "-r", "5", "-t", "60s"]
    assert command[4] == "20"
    with pytest.raises(ValueError):
        with_spawn_rate(command, 0)


def _plan(users: int = 100) -> Any:
    return resolve_run("pilot", host=LOOPBACK, duration_seconds=100, users=users)


def test_stage_specs_default_has_no_spawn_override() -> None:
    profile = cli.INGEST_PROFILES["pilot-1k"]
    stages = cli.stage_specs(profile, _plan(), spawn_rate=None, no_ramp=False)
    assert [s.label for s in stages] == ["warm", "half", "full"]
    assert [s.users for s in stages] == [25, 50, 100]
    assert all(s.spawn_rate is None for s in stages)


def test_stage_specs_spawn_rate_scales_with_users() -> None:
    profile = cli.INGEST_PROFILES["pilot-1k"]
    stages = cli.stage_specs(profile, _plan(), spawn_rate=20, no_ramp=False)
    assert [s.spawn_rate for s in stages] == [5, 10, 20]


def test_no_ramp_is_one_full_stage() -> None:
    profile = cli.INGEST_PROFILES["pilot-1k"]
    stages = cli.stage_specs(profile, _plan(20), spawn_rate=20, no_ramp=True)
    assert [(s.label, s.users, s.duration_seconds, s.spawn_rate) for s in stages] == [
        ("full", 20, 100, 20)
    ]


def test_dry_run_plan_records_overrides_and_stem(capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(
        [
            "pilot-1k",
            "--host",
            LOOPBACK,
            "--users",
            "20",
            "--spawn-rate",
            "20",
            "--no-ramp",
            "--environment-label",
            "local-compose-wc1",
            "--dry-run",
        ]
    )
    assert code == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["overrides"] == {"users": 20, "spawn_rate": 20, "no_ramp": True}
    assert [(s["label"], s["users"], s["spawn_rate"]) for s in plan["stages"]] == [("full", 20, 20)]
    assert plan["evidence_file_stem"] == "ingest-e2e-<date>-pilot-1k-local-compose-wc1"


def test_run_stages_records_relative_locust_paths_and_spawn_rate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[dict[str, Any]] = []
    run_dir = tmp_path / "locust" / "stem"
    run_dir.mkdir(parents=True)
    produced = run_dir / "pilot-x-e2e-full.json"
    produced.write_text("{}", encoding="utf-8")

    def fake_spawn(*_a: Any, **kwargs: Any) -> tuple[int, Path, str]:
        seen.append(kwargs)
        return 0, produced, ""

    monkeypatch.setattr(cli, "run_spawn_locust", fake_spawn)
    plan = _plan(20)
    stage = cli.stage_specs(cli.INGEST_PROFILES["pilot-1k"], plan, spawn_rate=7, no_ramp=True)[0]
    out = cli.run_stages(
        [(stage, plan)],
        credentials_json="[]",
        evidence_dir=run_dir,
        run_id="r",
        relative_to=tmp_path,
    )
    assert seen[0]["spawn_rate"] == 7
    assert out[0]["locust_evidence"] == "locust/stem/pilot-x-e2e-full.json"
    assert out[0]["spawn_rate"] == 7
