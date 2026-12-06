"""Start the content-bearing locust run of the capture-on profile (PRP-84 item 5).

Plain Python, no locust import: locust runs as an isolated subprocess, exactly as in
``profiles.runner.run_locust`` (same command, environment and evidence discovery), with
``locustfile_capture.py`` in place of ``profiles/locustfile.py``.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from profiles.definitions import RunPlan
from profiles.runner import REPO_ROOT, STARTUP_GRACE_SECONDS, build_command, build_env

CAPTURE_LOCUSTFILE = Path(__file__).resolve().parent / "locustfile_capture.py"


def build_capture_command(plan: RunPlan) -> list[str]:
    """The ``profiles.runner`` locust argument list with the capture locustfile swapped in."""
    command = build_command(plan)
    command[command.index("-f") + 1] = str(CAPTURE_LOCUSTFILE)
    return command


def run_capture_locust(
    plan: RunPlan,
    *,
    credentials_json: str,
    evidence_dir: Path,
    method: str,
    run_id: str,
    notes: dict[str, object] | None = None,
    suffix: str = "",
    seed: int = 0,
) -> tuple[int, Path | None, str]:
    """Run locust; return (exit code, newest evidence path or None, combined output tail)."""
    evidence_dir.mkdir(parents=True, exist_ok=True)
    before = {p: p.stat().st_mtime_ns for p in evidence_dir.glob("*.json")}
    done = subprocess.run(
        build_capture_command(plan),
        env=build_env(
            plan,
            credentials_json=credentials_json,
            evidence_dir=evidence_dir,
            method=method,
            run_id=run_id,
            notes=notes,
            suffix=suffix,
            seed=seed,
        ),
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=plan.duration_seconds + STARTUP_GRACE_SECONDS,
        check=False,
    )
    fresh = [
        p
        for p in evidence_dir.glob(f"{plan.profile.name}-*.json")
        if before.get(p) != p.stat().st_mtime_ns
    ]
    newest = max(fresh, key=lambda p: p.stat().st_mtime_ns) if fresh else None
    tail = (done.stdout + "\n" + done.stderr)[-4000:]
    return done.returncode, newest, tail
