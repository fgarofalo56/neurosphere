"""The quickstart snippet is well formed and carries no credential (runs in CI, no stack needed)."""

from __future__ import annotations

import ast
import re

from .onboarding_support import (
    BEGIN,
    DEV_PRODUCER_ID,
    END,
    dev_token,
    extract_snippet,
    quickstart_text,
)


def test_markers_appear_exactly_once_around_one_python_fence() -> None:
    text = quickstart_text()
    assert text.count(BEGIN) == 1
    assert text.count(END) == 1
    assert extract_snippet().strip()


def test_snippet_compiles_and_uses_the_sdk_entry_points() -> None:
    tree = ast.parse(extract_snippet())
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert {"init", "verify_connection", "agent_span", "flush", "shutdown"} <= called


def test_snippet_takes_its_credential_from_the_environment() -> None:
    snippet = extract_snippet()
    tree = ast.parse(snippet)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "init":
                names = {kw.arg for kw in node.keywords}
                assert "token" not in names, "init must read the token from the environment"
                assert len(node.args) == 0
    # The credential variables are named in the doc around the snippet, never given a value.
    assert "NS_AGENT_INGEST_TOKEN" in quickstart_text()


def test_no_token_literal_in_the_snippet_or_the_doc() -> None:
    snippet = extract_snippet()
    doc = quickstart_text()
    secret = dev_token().split(".", 1)[1]
    for text in (snippet, doc):
        assert secret not in text, "the dev secret must stay in the ingest runbook only"
        assert DEV_PRODUCER_ID + "." not in text
        assert not re.search(r"Bearer\s+[^<\s]", text)  # a placeholder in angle brackets is fine
    # Every string literal in the snippet is short and not credential-shaped.
    for node in ast.walk(ast.parse(snippet)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            assert not re.fullmatch(r"[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]{16,}", node.value)


def test_doc_marks_the_dev_secret_as_dev_only_and_hosted_as_administrator_registered() -> None:
    text = quickstart_text().lower()
    assert "dev only" in text
    assert "administrator registers a producer" in text
