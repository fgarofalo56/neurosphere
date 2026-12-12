"""Run the portable conformance suites of one backend (PRP-89 item 2).

    python scripts/portable/run_conformance.py --backend postgres

What it does, in order:

1. Discovers the backend's compose fragment, ``infra/compose/portable/<backend>.yml``, and its
   suites, the files ``tests/conformance/*/test_*_<backend>.py``.
2. Brings the fragment up with ``docker compose up -d --wait``, unless it is already running.
3. Runs ``pytest -m portable`` on those files with ``NS_PORTABLE_<BACKEND>_REQUIRED=1``, so a suite
   that cannot reach its database fails instead of skipping. The flag name is derived from the
   backend name (``postgres`` gives ``NS_PORTABLE_POSTGRES_REQUIRED``, ``my-sql`` gives
   ``NS_PORTABLE_MY_SQL_REQUIRED``); adding a backend means adding a fragment and a suite, not
   editing this script.
4. Tears the fragment down (``down -v``), but only when this run started it. A fragment that was
   already running is reused and left running.

Selecting a backend by file name: a suite belongs to a backend when its file name ends in
``_<backend>.py`` and starts with ``test_`` (``test_catalog_backend_postgres.py``). The files of
other backends and the backend-neutral ones (``test_*_inmemory.py``) are not run here; plain
``pytest`` runs those.

Exit status: the pytest exit code; ``1`` when pytest passed but not one test actually ran (all
skipped or none selected); ``2`` for a backend with no fragment or no suite; the compose exit code
when the fragment cannot be started. Works on Windows and Linux (no shell is involved).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Protocol

ROOT = Path(__file__).resolve().parents[2]
FRAGMENTS = Path("infra/compose/portable")
SUITES = Path("tests/conformance")
BACKEND_NAME = re.compile(r"[a-z][a-z0-9-]*")


class Tools(Protocol):
    """The two ways this script touches the machine, so tests can replace them."""

    def capture(self, command: Sequence[str]) -> tuple[int, str]:
        """Run to completion and return the exit code and standard output."""
        ...

    def run(self, command: Sequence[str], env: Mapping[str, str] | None = None) -> int:
        """Run with output passed through and return the exit code."""
        ...


class SubprocessTools:
    def __init__(self, cwd: Path) -> None:
        self._cwd = cwd

    def capture(self, command: Sequence[str]) -> tuple[int, str]:
        done = subprocess.run(
            list(command),
            cwd=self._cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        return done.returncode, done.stdout

    def run(self, command: Sequence[str], env: Mapping[str, str] | None = None) -> int:
        return subprocess.run(
            list(command),
            cwd=self._cwd,
            env=None if env is None else dict(env),
            check=False,
        ).returncode


def required_flag(backend: str) -> str:
    """Environment variable that makes the suites of ``backend`` fail instead of skip."""
    return f"NS_PORTABLE_{re.sub(r'[^A-Za-z0-9]', '_', backend).upper()}_REQUIRED"


def discover_fragments(root: Path) -> dict[str, Path]:
    """Backend name to compose file, from ``infra/compose/portable/*.yml``."""
    return {p.stem: p for p in sorted((root / FRAGMENTS).glob("*.yml"))}


def discover_suites(root: Path, backend: str) -> list[Path]:
    """The suite files of ``backend``: ``tests/conformance/*/test_*_<backend>.py``."""
    if BACKEND_NAME.fullmatch(backend) is None:
        raise ValueError(f"not a backend name: {backend!r}")
    return sorted((root / SUITES).glob(f"*/test_*_{backend.replace('-', '_')}.py"))


def _compose(file: Path, *args: str) -> list[str]:
    return ["docker", "compose", "-f", str(file), *args]


def fragment_running(tools: Tools, file: Path) -> bool:
    """True when every service of the fragment is running."""
    declared_rc, declared = tools.capture(_compose(file, "config", "--services"))
    running_rc, running = tools.capture(_compose(file, "ps", "--status", "running", "--services"))
    wanted = set(declared.split())
    return declared_rc == 0 and running_rc == 0 and bool(wanted) and wanted <= set(running.split())


def tests_run(junit: Path) -> int:
    """Tests that really ran in a junit file: not skipped. ``0`` when there is no usable file."""
    try:
        root = ET.parse(junit).getroot()  # noqa: S314
    except (OSError, ET.ParseError):
        return 0
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    total = sum(int(s.get("tests", "0")) - int(s.get("skipped", "0")) for s in suites)
    return max(total, 0)


def run_conformance(
    backend: str,
    root: Path = ROOT,
    tools: Tools | None = None,
    environ: Mapping[str, str] | None = None,
    python: str = sys.executable,
) -> int:
    tools = tools or SubprocessTools(root)
    environ = os.environ if environ is None else environ
    fragments = discover_fragments(root)
    if backend not in fragments:
        known = ", ".join(sorted(fragments)) or "none"
        print(f"no compose fragment for backend {backend!r} (found: {known})", file=sys.stderr)
        return 2
    suites = discover_suites(root, backend)
    if not suites:
        print(f"no suite named tests/conformance/*/test_*_{backend}.py", file=sys.stderr)
        return 2
    fragment = fragments[backend]
    junit_dir = root / "temp" / "portable"
    junit_dir.mkdir(parents=True, exist_ok=True)
    junit = junit_dir / f"{backend}-junit.xml"
    junit.unlink(missing_ok=True)

    started = False
    try:
        if fragment_running(tools, fragment):
            print(f"{fragment.name} is already running: reusing it, leaving it running")
        else:
            started = True  # even a failed start may leave containers behind
            up = tools.run(_compose(fragment, "up", "-d", "--wait"))
            if up != 0:
                print(f"docker compose up failed with exit code {up}", file=sys.stderr)
                return up
        env = {**environ, required_flag(backend): "1"}
        relative = [p.relative_to(root).as_posix() for p in suites]
        code = tools.run(
            [python, "-m", "pytest", "-m", "portable", "-q", f"--junitxml={junit}", *relative],
            env,
        )
        if code != 0:
            return code
        if tests_run(junit) == 0:
            print(
                "pytest passed but not one test ran (all skipped or none selected)", file=sys.stderr
            )
            return 1
        return 0
    finally:
        if started:
            tools.run(_compose(fragment, "down", "-v"))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--backend", required=True, help="fragment name, e.g. postgres")
    args = parser.parse_args(argv)
    if shutil.which("docker") is None:
        print("docker is not on PATH", file=sys.stderr)
        return 127
    return run_conformance(args.backend)


if __name__ == "__main__":
    sys.exit(main())
