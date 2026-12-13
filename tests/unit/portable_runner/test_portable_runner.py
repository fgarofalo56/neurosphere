"""Tests for scripts/portable/run_conformance.py: discovery, zero-test failure, teardown rule,
existing-container safety, ``--list`` and unmatched portable files.

No Docker and no database: ``docker`` and ``pytest`` are replaced by a recording fake.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_SPEC = importlib.util.spec_from_file_location(
    "portable_run_conformance", ROOT / "scripts" / "portable" / "run_conformance.py"
)
assert _SPEC is not None and _SPEC.loader is not None
runner = importlib.util.module_from_spec(_SPEC)
sys.modules["portable_run_conformance"] = runner
_SPEC.loader.exec_module(runner)

JUNIT = '<testsuites><testsuite name="p" tests="{tests}" skipped="{skipped}"/></testsuites>'


def make_tree(root: Path) -> None:
    fragments = root / "infra" / "compose" / "portable"
    fragments.mkdir(parents=True)
    (fragments / "postgres.yml").write_text("name: x\n", encoding="utf-8")
    (fragments / "redis.yml").write_text("name: y\n", encoding="utf-8")
    for directory, names in {
        "catalog_backend": ["test_catalog_postgres.py", "test_catalog_inmemory.py", "conftest.py"],
        "documents_security": ["test_policy_postgres.py", "test_policy_redis.py"],
        "empty_suite": ["test_postgres.py"],  # no middle part: not a suite of the backend
    }.items():
        folder = root / "tests" / "conformance" / directory
        folder.mkdir(parents=True)
        for name in names:
            (folder / name).write_text("", encoding="utf-8")


class FakeTools:
    """Records every command. ``running`` is whether the fragment is up; ``tests`` and
    ``skipped`` are what the fake pytest reports in its junit file.
    """

    def __init__(
        self,
        *,
        running: bool,
        pytest_code: int = 0,
        tests: int = 3,
        skipped: int = 0,
        up_code: int = 0,
        pytest_raises: bool = False,
        exists: bool | None = None,
        ps_code: int = 0,
        down_code: int = 0,
    ) -> None:
        self.running = running
        self.exists = running if exists is None else exists
        self.ps_code = ps_code
        self.down_code = down_code
        self.pytest_code = pytest_code
        self.tests = tests
        self.skipped = skipped
        self.up_code = up_code
        self.pytest_raises = pytest_raises
        self.calls: list[list[str]] = []
        self.pytest_env: Mapping[str, str] = {}

    def capture(self, command: Sequence[str]) -> tuple[int, str]:
        self.calls.append(list(command))
        if "config" in command:
            return 0, "postgres\n"
        if "-a" in command:  # ps -a -q: container ids, running or not
            if self.ps_code != 0:
                return self.ps_code, ""
            return 0, "abc123\n" if self.exists else ""
        return 0, "postgres\n" if self.running else ""

    def run(self, command: Sequence[str], env: Mapping[str, str] | None = None) -> int:
        self.calls.append(list(command))
        if "pytest" in command:
            self.pytest_env = env or {}
            if self.pytest_raises:
                raise KeyboardInterrupt
            junit = next(c for c in command if c.startswith("--junitxml=")).split("=", 1)[1]
            Path(junit).write_text(
                JUNIT.format(tests=self.tests, skipped=self.skipped), encoding="utf-8"
            )
            return self.pytest_code
        if "up" in command:
            return self.up_code
        return self.down_code if "down" in command else 0

    def verbs(self) -> list[str]:
        """``up``, ``down`` and ``pytest`` in the order they ran (queries left out)."""
        found = []
        for call in self.calls:
            if "pytest" in call:
                found.append("pytest")
            elif "up" in call:
                found.append("up")
            elif "down" in call:
                found.append("down")
        return found


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    make_tree(tmp_path)
    return tmp_path


def run(tree: Path, tools: FakeTools, backend: str = "postgres") -> int:
    return runner.run_conformance(backend, tree, tools, environ={"KEEP": "1"}, python="py")


# ------------------------------------------------------------------ discovery


def test_fragments_are_found_by_file_name(tree: Path) -> None:
    assert sorted(runner.discover_fragments(tree)) == ["postgres", "redis"]


def test_suites_are_selected_by_backend_suffix(tree: Path) -> None:
    names = [p.name for p in runner.discover_suites(tree, "postgres")]
    assert names == ["test_catalog_postgres.py", "test_policy_postgres.py"]
    assert [p.name for p in runner.discover_suites(tree, "redis")] == ["test_policy_redis.py"]


def test_a_backend_name_cannot_inject_a_glob() -> None:
    with pytest.raises(ValueError):
        runner.discover_suites(ROOT, "*")


def test_required_flag_is_derived_from_the_backend_name() -> None:
    assert runner.required_flag("postgres") == "NS_PORTABLE_POSTGRES_REQUIRED"
    assert runner.required_flag("my-sql") == "NS_PORTABLE_MY_SQL_REQUIRED"


def test_the_repository_has_a_postgres_fragment_and_suite() -> None:
    assert "postgres" in runner.discover_fragments(ROOT)
    assert runner.discover_suites(ROOT, "postgres")


def test_unknown_backend_or_missing_suite_is_exit_2(tree: Path) -> None:
    tools = FakeTools(running=False)
    assert run(tree, tools, "nosuch") == 2
    (tree / "infra" / "compose" / "portable" / "kafka.yml").write_text("", encoding="utf-8")
    assert run(tree, tools, "kafka") == 2
    assert tools.calls == []  # nothing started


# ------------------------------------------------------------------ run and teardown


def test_fresh_start_runs_the_suites_with_the_flag_and_tears_down(tree: Path) -> None:
    tools = FakeTools(running=False)
    assert run(tree, tools) == 0
    assert tools.verbs() == ["up", "pytest", "down"]
    pytest_call = next(c for c in tools.calls if "pytest" in c)
    assert pytest_call[:5] == ["py", "-m", "pytest", "-m", "portable"]
    assert pytest_call[-2:] == [
        "tests/conformance/catalog_backend/test_catalog_postgres.py",
        "tests/conformance/documents_security/test_policy_postgres.py",
    ]
    assert tools.pytest_env["NS_PORTABLE_POSTGRES_REQUIRED"] == "1"
    assert tools.pytest_env["KEEP"] == "1"
    down = next(c for c in tools.calls if "down" in c)
    assert down[-2:] == ["down", "-v"]


def test_a_fragment_that_was_already_running_is_reused_and_left_running(tree: Path) -> None:
    tools = FakeTools(running=True)
    assert run(tree, tools) == 0
    assert tools.verbs() == ["pytest"]  # no up, no down


def test_a_running_fragment_is_left_running_when_the_tests_fail(tree: Path) -> None:
    tools = FakeTools(running=True, pytest_code=1)
    assert run(tree, tools) == 1
    assert "down" not in tools.verbs()


def test_teardown_happens_when_pytest_is_interrupted(tree: Path) -> None:
    tools = FakeTools(running=False, pytest_raises=True)
    with pytest.raises(KeyboardInterrupt):
        run(tree, tools)
    assert tools.verbs() == ["up", "pytest", "down"]


def test_a_failed_start_is_cleaned_up_and_reported_and_runs_no_tests(tree: Path) -> None:
    tools = FakeTools(running=False, up_code=17)
    assert run(tree, tools) == 17
    assert tools.verbs() == ["up", "down"]


@pytest.mark.parametrize("code", [1, 2, 5])
def test_the_pytest_exit_code_is_propagated(tree: Path, code: int) -> None:
    tools = FakeTools(running=False, pytest_code=code)
    assert run(tree, tools) == code
    assert tools.verbs() == ["up", "pytest", "down"]


# ------------------------------------------------------------------ zero tests


@pytest.mark.parametrize(("tests", "skipped"), [(0, 0), (4, 4)], ids=["none", "all-skipped"])
def test_zero_tests_that_ran_is_a_failure_even_when_pytest_passed(
    tree: Path, tests: int, skipped: int
) -> None:
    tools = FakeTools(running=False, tests=tests, skipped=skipped)
    assert run(tree, tools) == 1
    assert tools.verbs()[-1] == "down"  # still tears down what it started


def test_some_skips_are_fine_when_other_tests_ran(tree: Path) -> None:
    assert run(tree, FakeTools(running=True, tests=5, skipped=2)) == 0


def test_a_missing_junit_file_counts_as_zero(tmp_path: Path) -> None:
    assert runner.tests_run(tmp_path / "absent.xml") == 0
    broken = tmp_path / "broken.xml"
    broken.write_text("<not xml", encoding="utf-8")
    assert runner.tests_run(broken) == 0


# ------------------------------------------------------------------ existing containers


def test_a_partly_running_fragment_is_brought_up_but_never_torn_down(tree: Path) -> None:
    tools = FakeTools(running=False, exists=True)
    assert run(tree, tools) == 0
    assert tools.verbs() == ["up", "pytest"]


def test_an_exited_init_service_counts_as_existing_and_is_not_torn_down(tree: Path) -> None:
    tools = FakeTools(running=False, exists=True, pytest_code=1)
    assert run(tree, tools) == 1
    assert "down" not in tools.verbs()


def test_a_failed_up_on_existing_containers_does_not_tear_them_down(tree: Path) -> None:
    tools = FakeTools(running=False, exists=True, up_code=9)
    assert run(tree, tools) == 9
    assert tools.verbs() == ["up"]


def test_a_failing_ps_aborts_and_starts_and_stops_nothing(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tools = FakeTools(running=False, ps_code=1)
    assert run(tree, tools) == 3
    assert tools.verbs() == []
    assert "nothing was started or stopped" in capsys.readouterr().err


# ------------------------------------------------------------------ teardown failure


def test_a_failing_teardown_is_printed_and_fails_a_passing_run(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tools = FakeTools(running=False, down_code=4)
    assert run(tree, tools) == 1
    assert "down -v failed with exit code 4" in capsys.readouterr().err


def test_a_failing_teardown_keeps_the_test_failure_code(tree: Path) -> None:
    assert run(tree, FakeTools(running=False, pytest_code=5, down_code=4)) == 5


# ------------------------------------------------------------------ --list and unmatched files

MARKED = "import pytest\n\npytestmark = pytest.mark.portable\n"


def test_list_shows_directories_backends_and_fragments(tree: Path) -> None:
    text = "\n".join(runner.list_report(tree))
    assert "catalog_backend: postgres" in text
    assert "documents_security: postgres, redis" in text
    assert "empty_suite: (no backend suite)" in text
    assert "postgres: infra/compose/portable/postgres.yml" in text
    assert "unmatched" not in text


def test_list_flags_a_marked_file_that_matches_no_fragment(tree: Path) -> None:
    folder = tree / "tests" / "conformance" / "catalog_backend"
    (folder / "test_catalog_postgress.py").write_text(MARKED, encoding="utf-8")
    (folder / "test_other_mysql.py").write_text("# only the word portable\n", encoding="utf-8")
    text = "\n".join(runner.list_report(tree))
    assert "unmatched" in text
    assert "tests/conformance/catalog_backend/test_catalog_postgress.py" in text
    assert "test_other_mysql" not in text


def test_the_marker_is_found_without_importing_the_module(tree: Path) -> None:
    boom = tree / "tests" / "conformance" / "empty_suite" / "test_boom_mysql.py"
    boom.write_text(
        "raise RuntimeError('imported')\n@pytest.mark.portable\ndef f(): ...\n", encoding="utf-8"
    )
    assert runner.unmatched_portable_files(tree, ["postgres", "redis"]) == [boom]


def test_a_run_warns_about_an_unmatched_marked_file(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    stray = tree / "tests" / "conformance" / "catalog_backend" / "test_catalog_postgress.py"
    stray.write_text(MARKED, encoding="utf-8")
    assert run(tree, FakeTools(running=True)) == 0
    assert "test_catalog_postgress.py uses the portable marker" in capsys.readouterr().err


def test_main_list_needs_no_docker_and_backend_is_otherwise_required(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert runner.main(["--list"]) == 0
    assert "fragments" in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        runner.main([])
    assert exc.value.code == 2


def test_the_repository_conformance_directories_are_listed() -> None:
    text = "\n".join(runner.list_report(ROOT))
    assert "catalog_backend: postgres" in text
    assert "documents_security: postgres" in text
