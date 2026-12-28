"""Issue 408: the shared rules redact everything the four rule sets redacted before.

``frozen_rule_sets`` holds the old patterns. Two kinds of proof, over a corpus of every credential
kind, personal data, look-alikes and seeded random strings:

- the rewritten finders (JWT, email, named secrets) give exactly the spans of the old patterns;
- end to end, what a set leaves of a text is a subsequence of what the old set left, so no
  character that used to be masked comes back. The one exception is the aggregate point id
  (issue 483), which has its own tests in ``test_docs_and_point_ids.py``.

Failures name the sample, never its value.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable
from typing import Final

import pytest
from neurosphere_api.copilot.redaction import redact_for_storage
from neurosphere_core.audit.content_guard import find_sensitive_content
from neurosphere_core.audit.siem import to_siem_signal
from neurosphere_core.classification import text_rules
from neurosphere_core.copilot.models import redact_text as copilot_redact
from neurosphere_core.observability import redact_text as log_redact

from . import frozen_rule_sets as old
from .rule_set_corpus import CREDENTIALS, LOOK_ALIKES, PERSONAL, random_texts, samples, secret_of

SAMPLES: Final = tuple(samples())
RANDOM: Final = 6000
KEY: Final = b"pseudonym-key-for-tests"
_MARKER: Final = re.compile(r"\[(?:[a-z-]+|REDACTED)\]|person-[0-9a-f]{10}")


def _left(output: str) -> str:
    """The original characters an output still shows."""
    return _MARKER.sub("", output)


def _is_subsequence(part: str, whole: str) -> bool:
    rest = iter(whole)
    return all(char in rest for char in part)


def _siem(text: str) -> str:
    return str(to_siem_signal("test", {"note": text})["signal"]["note"])


def _store(text: str) -> str:
    return redact_for_storage(text, key=KEY, max_chars=1_000_000)


SETS: Final[dict[str, tuple[Callable[[str], str], Callable[[str], str]]]] = {
    "copilot": (old.copilot_redact, copilot_redact),
    "log": (old.log_redact, log_redact),
    "siem": (lambda t: old.siem_scrub(old.log_redact(t)), _siem),
    "store": (lambda t: old.store_redact(t, key=KEY), _store),
}


@pytest.mark.parametrize("name", sorted(SETS))
def test_nothing_masked_before_is_shown_now(name: str) -> None:
    before, after = SETS[name]
    for sample in SAMPLES:
        assert _is_subsequence(_left(after(sample.text)), _left(before(sample.text))), sample.label


@pytest.mark.parametrize("name", sorted(SETS))
def test_nothing_masked_before_is_shown_now_in_random_text(name: str) -> None:
    before, after = SETS[name]
    for index, text in enumerate(random_texts(RANDOM, name)):
        if re.search(r"agg-[0-9a-f]{40}", text):
            continue
        assert _is_subsequence(_left(after(text)), _left(before(text))), f"{name} case {index}"


# --- exact equality where the category set must not move -------------------------------------


def _guard(text: str) -> list[str]:
    return [category for _, category in find_sensitive_content({"note": text})]


def test_audit_guard_reports_exactly_the_same_categories() -> None:
    """The guard refuses the audited change, so more is as wrong here as less."""
    texts = [s.text for s in SAMPLES] + list(LOOK_ALIKES.values())
    texts += random_texts(RANDOM, "audit")
    for index, text in enumerate(texts):
        assert _guard(text) == old.audit_findings(text), index


def test_jwt_and_email_finders_equal_the_old_patterns() -> None:
    texts = [s.text for s in SAMPLES] + list(random_texts(RANDOM * 2, "finders"))
    jwts = emails = 0
    for index, text in enumerate(texts):
        jwt = [m.span() for m in old.LINEAR_SUSPECTS["copilot jwt"].finditer(text)]
        email = [m.span() for m in old.LINEAR_SUSPECTS["copilot email"].finditer(text)]
        assert text_rules.jwt_spans(text) == jwt, index
        assert text_rules.email_spans(text) == email, index
        jwts += len(jwt)
        emails += len(email)
    assert jwts > 100 and emails > 500, (jwts, emails)


def test_named_secret_rule_equals_the_old_pattern() -> None:
    pattern = old.LINEAR_SUSPECTS["copilot key=value"]
    hits = 0
    for index, text in enumerate(
        [s.text for s in SAMPLES] + list(random_texts(RANDOM * 2, "named"))
    ):
        expected, count = pattern.subn(r"\1[credential]", text)
        actual = text_rules.mask_named_secrets(text, "[credential]")
        assert actual == expected, index
        hits += count
    assert hits > 500, hits


# --- what each set does with each kind, pinned -----------------------------------------------


def _masked(redactor: Callable[[str], str]) -> set[str]:
    """Kinds whose secret part does not survive in plain prose."""
    found: set[str] = set()
    for kind, build in {**CREDENTIALS, **PERSONAL}.items():
        gone = True
        for seed in range(3):
            value = build(random.Random(f"408:{kind}:{seed}"))
            secret = secret_of(kind, value) if kind in CREDENTIALS else value
            gone = gone and secret not in redactor(f"note {value} end")
        if gone:
            found.add(kind)
    return found


_NEW_FOR_LOGS: Final = frozenset(
    {
        "account_key_assignment",  # spaces around the "="
        "apim_subscription_key_header",
        "apim_subscription_key_query",
        "aws_access_key_id",
        "azure_openai_api_key_header",
        "github_fine_grained_pat",
        "github_oauth_or_app_token",
        "github_pat_classic",
        "openai_style_sk",
        "private_key_block",
        "private_key_block_truncated",
        "sk_pk_underscore",
        "slack_xoxb",
    }
)
_NEW_FOR_COPILOT: Final = frozenset(
    {
        "apim_subscription_key_header",
        "apim_subscription_key_query",
        "aws_access_key_id",  # the ASIA prefix; AKIA was masked before
    }
)
#: Kinds a set masks now and did not mask before. Each is a credential format of the PRP-101
#: detectors, so nothing but a credential, or text in the exact shape of one, is newly hidden.
#: The audit guard is not here: its categories are unchanged (test above).
NEWLY_MASKED: Final[dict[str, frozenset[str]]] = {
    "copilot": _NEW_FOR_COPILOT,
    "store": _NEW_FOR_COPILOT,
    # The SIEM scrub already masked JWTs and the ``password@host`` of a URL.
    "siem": _NEW_FOR_LOGS,
    "log": _NEW_FOR_LOGS
    | {
        "github_app_installation_stateless",
        "jwt",
        "url_with_at_in_username",
        "url_with_userinfo",
    },
}


@pytest.mark.parametrize("name", sorted(SETS))
def test_newly_masked_kinds_are_exactly_the_listed_ones(name: str) -> None:
    before, after = SETS[name]
    was, now = _masked(before), _masked(after)
    assert was <= now
    assert now - was == NEWLY_MASKED[name]


@pytest.mark.parametrize("name", sorted(SETS))
def test_the_markers_of_the_old_rules_are_unchanged(name: str) -> None:
    """A text whose values the old set already masked gives the same output, byte for byte."""
    before, after = SETS[name]
    same = 0
    for sample in SAMPLES:
        kind, _, context = sample.label.partition("/")
        if kind in NEWLY_MASKED[name] or context.endswith("glued"):
            continue
        old_output = before(sample.text)
        if sample.value not in old_output and kind not in CREDENTIALS:
            assert after(sample.text) == old_output, sample.label
            same += 1
    assert same > 20, same


def test_look_alikes_are_treated_as_before() -> None:
    for name, (before, after) in SETS.items():
        for label, text in LOOK_ALIKES.items():
            assert after(text) == before(text), f"{name}/{label}"
