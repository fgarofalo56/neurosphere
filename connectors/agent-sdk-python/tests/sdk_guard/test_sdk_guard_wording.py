"""PRP-114 criterion 8: the guard never presents itself as a control.

"enforce", "enforced", "block" and "blocked" may not appear in the guard's public names,
docstrings, log messages or the quickstart's guard section, except inside the one allowed
sentence.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from neurosphere_agent import guard

ALLOWED = (
    "The guard is cooperative, not a security boundary; enforcement happens only at the gateway "
    "(PRP-112) and on NeuroSphere's own tool paths (PRP-113)"
)
BANNED = re.compile(r"\b(enforce|enforced|block|blocked)\b", re.IGNORECASE)
_GUARD_DIR = Path(guard.__file__).resolve().parent
_QUICKSTART = Path(__file__).resolve().parents[4] / "docs" / "connectors" / "quickstart.md"
_SECTION = "## 8. Policy guard (cooperative)"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _clean(text: str) -> str:
    return _flat(text).replace(ALLOWED, "")


def _strings_that_reach_people(path: Path) -> list[str]:
    """Docstrings and string arguments of logging calls in one module."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = ast.get_docstring(node)
            if doc:
                out.append(doc)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("debug", "info", "warning", "error", "exception")
        ):
            out.extend(
                arg.value
                for arg in node.args
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
            )
    return out


def test_public_names_avoid_control_words() -> None:
    names = list(guard.__all__)
    for name in guard.__all__:
        obj = getattr(guard, name)
        if isinstance(obj, type):
            names.extend(n for n in vars(obj) if not n.startswith("_"))
    assert not [n for n in names if BANNED.search(n.replace("_", " "))]


def test_docstrings_and_log_messages_avoid_control_words() -> None:
    found: list[str] = []
    for path in sorted(_GUARD_DIR.glob("*.py")):
        for text in _strings_that_reach_people(path):
            if BANNED.search(_clean(text)):
                found.append(f"{path.name}: {text[:80]}")
    assert found == []


def test_the_allowed_sentence_is_present() -> None:
    assert ALLOWED in _flat(guard.__doc__ or "")


def test_quickstart_guard_section_avoids_control_words() -> None:
    text = _QUICKSTART.read_text(encoding="utf-8")
    assert _SECTION in text
    section = text.split(_SECTION, 1)[1].split("\n## ", 1)[0]
    assert ALLOWED in _flat(section)
    assert not BANNED.search(_clean(section))
