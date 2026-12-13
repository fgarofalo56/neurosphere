"""Run the portable conformance suites of one backend (PRP-89 item 2).

    python scripts/portable/run_conformance.py --backend postgres

What it does, in order:

1. Discovers the backend's compose fragment, ``infra/compose/portable/<backend>.yml``, and its
   suites, the files ``tests/conformance/*/test_*_<backend>.py``.
2. Looks at the fragment with ``docker compose ps -a -q``. No container at all: the runner starts
   it (``up -d --wait``) and owns it. Any container already there (running, partly running, or an
   exited one-shot init service): the runner did not start it and never tears it down; when the
   containers are not all running it only runs ``up -d --wait`` to bring them up. When ``ps``
   itself fails, it aborts (exit ``3``) having started and stopped nothing.
3. Runs ``pytest -m portable`` on those files with ``NS_PORTABLE_<BACKEND>_REQUIRED=1``, so a suite
   that cannot reach its database fails instead of skipping. The flag name is derived from the
   backend name (``postgres`` gives ``NS_PORTABLE_POSTGRES_REQUIRED``, ``my-sql`` gives
   ``NS_PORTABLE_MY_SQL_REQUIRED``); adding a backend means adding a fragment and a suite, not
   editing this script.
4. Tears the fragment down (``down -v``), but only when this run started it. A fragment that
   already had containers is reused and left alone. A failing teardown is printed and turns an
   otherwise passing run into exit ``1``.

``--list`` prints every directory under ``tests/conformance/`` with the backends it has suites
for, the discovered fragments, and any file that uses the ``portable`` marker (found by parsing the
source, never importing it) but matches no fragment. It needs no Docker and exits ``0``.
``--backend`` is required unless ``--list`` is given. A ``--backend`` run prints the same unmatched
files as a warning, so a misnamed suite cannot be skipped silently.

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
import ast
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


def existing_containers(tools: Tools, file: Path) -> bool | None:
    """True when any container of the fragment exists (running or not); ``None`` if ``ps`` fails."""
    code, out = tools.capture(_compose(file, "ps", "-a", "-q"))
    if code != 0:
        return None
    return bool(out.split())


def _uses_portable_marker(source: str) -> bool:
    """True when the source uses ``mark.portable``; read from the text, never imported."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return re.search(r"\bmark\.portable\b", source) is not None
    return any(
        isinstance(n, ast.Attribute)
        and n.attr == "portable"
        and isinstance(n.value, ast.Attribute)
        and n.value.attr == "mark"
        for n in ast.walk(tree)
    )


def suites_by_directory(root: Path, backends: Sequence[str]) -> dict[str, list[str]]:
    """Each directory under ``tests/conformance/`` to the backends it has suites for."""
    found: dict[str, list[str]] = {}
    base = root / SUITES
    for folder in sorted(p for p in base.glob("[!._]*") if p.is_dir()):
        found[folder.name] = [
            b for b in backends if any(folder.glob(f"test_*_{b.replace('-', '_')}.py"))
        ]
    return found


def unmatched_portable_files(root: Path, backends: Sequence[str]) -> list[Path]:
    """Files using the ``portable`` marker whose name matches no ``test_*_<backend>.py``."""
    matched = {p for b in backends for p in discover_suites(root, b)}
    out = []
    for path in sorted((root / SUITES).glob("*/*.py")):
        if path in matched:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if _uses_portable_marker(text):
            out.append(path)
    return out


def list_report(root: Path) -> list[str]:
    """Lines for ``--list``: suite directories with their backends, fragments, unmatched files."""
    fragments = discover_fragments(root)
    names = sorted(fragments)
    lines = ["suite directories (tests/conformance/):"]
    for directory, backends in suites_by_directory(root, names).items():
        lines.append(f"  {directory}: {', '.join(backends) if backends else '(no backend suite)'}")
    lines.append("fragments (infra/compose/portable/):")
    lines.extend(f"  {n}: {fragments[n].relative_to(root).as_posix()}" for n in names)
    if not names:
        lines.append("  (none)")
    unmatched = unmatched_portable_files(root, names)
    if unmatched:
        lines.append("unmatched (portable marker, name matches no fragment):")
        lines.extend(f"  {p.relative_to(root).as_posix()}" for p in unmatched)
    return lines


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

    for stray in unmatched_portable_files(root, sorted(fragments)):
        print(
            f"warning: {stray.relative_to(root).as_posix()} uses the portable marker but matches "
            "no fragment (test_*_<backend>.py); no backend run picks it up",
            file=sys.stderr,
        )
    existing = existing_containers(tools, fragment)
    if existing is None:
        print(
            f"docker compose ps failed for {fragment.name}: cannot tell whether it is running; "
            "nothing was started or stopped",
            file=sys.stderr,
        )
        return 3
    # Only a fragment with no container at all was started by this run, so only that is torn down.
    started = not existing
    try:
        code = _bring_up_and_test(
            tools, fragment, existing, suites, root, junit, backend, environ, python
        )
    finally:
        down = tools.run(_compose(fragment, "down", "-v")) if started else 0
        if down != 0:
            print(f"docker compose down -v failed with exit code {down}", file=sys.stderr)
    if down != 0 and code == 0:
        return 1
    return code


def _bring_up_and_test(
    tools: Tools,
    fragment: Path,
    existing: bool,
    suites: Sequence[Path],
    root: Path,
    junit: Path,
    backend: str,
    environ: Mapping[str, str],
    python: str,
) -> int:
    if existing and fragment_running(tools, fragment):
        print(f"{fragment.name} is already running: reusing it, leaving it running")
    else:
        if existing:
            print(f"{fragment.name} has containers that are not all running: starting them")
        up = tools.run(_compose(fragment, "up", "-d", "--wait"))
        if up != 0:
            print(f"docker compose up failed with exit code {up}", file=sys.stderr)
            return up
    env = {**environ, required_flag(backend): "1"}
    relative = [p.relative_to(root).as_posix() for p in suites]
    code = tools.run(
        [python, "-m", "pytest", "-m", "portable", "-q", f"--junitxml={junit}", *relative], env
    )
    if code != 0:
        return code
    if tests_run(junit) == 0:
        print("pytest passed but not one test ran (all skipped or none selected)", file=sys.stderr)
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--backend", help="fragment name, e.g. postgres (required without --list)")
    parser.add_argument(
        "--list", action="store_true", help="show suite directories, backends and fragments"
    )
    args = parser.parse_args(argv)
    if args.list:
        print("\n".join(list_report(ROOT)))
        return 0
    if not args.backend:
        parser.error("--backend is required unless --list is given")
    if shutil.which("docker") is None:
        print("docker is not on PATH", file=sys.stderr)
        return 127
    return run_conformance(args.backend)


if __name__ == "__main__":
    sys.exit(main())
