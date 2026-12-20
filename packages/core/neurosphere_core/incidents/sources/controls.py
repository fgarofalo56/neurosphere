"""Control-evidence source (the compliance summary words, read only).

Clarification 2: the control library has no pass/fail result, only a summary word per control
(``evidence_present``, ``evidence_partial``, ``no_evidence``; ``customer_responsibility`` is
never a signal). A "failed control" is a control whose word WORSENS between two evaluations.

The rule's evaluation state keeps, per control, the last word seen and, while the control stays
below where it was, the episode it worsened in::

    {"controls": {"<control id>": {"word": "...", "episode": "<timestamp>" | null}}}

The first evaluation only records the baseline. While a control stays degraded the source
reports it every pass with the SAME dedup key (one signal per episode, so it is not a repeat
and it is not "cleared"); when it returns to ``evidence_present`` the episode ends and the
evaluator can record ``signal_cleared``. Severity: ``no_evidence`` is ``high``, a partial
drop ``medium``. The subject is ``<cloud>:<customer>:compliance:control:<control id>``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Any, Final

from neurosphere_core.incidents.models import AlertRule, format_ts
from neurosphere_core.incidents.sources.base import (
    MAX_SIGNALS_PER_RULE,
    SourceRead,
    make_signal,
)

__all__ = ["ControlSource", "ControlSummaryReader", "control_canonical_id"]

ControlSummaryReader = Callable[[str, str, datetime], Awaitable[Mapping[str, str]]]
"""``(customer_id, domain_id, now)`` -> summary word per control id for that domain."""

_RANK: Final = {"no_evidence": 0, "evidence_partial": 1, "evidence_present": 2}
_MAX_CONTROLS: Final = 1000


def control_canonical_id(cloud: str, customer_id: str, control_id: str) -> str:
    return f"{cloud}:{customer_id}:compliance:control:{control_id}"


class ControlSource:
    @property
    def source(self) -> str:
        return "control_failure"

    def __init__(self, summaries: ControlSummaryReader) -> None:
        self._summaries = summaries

    async def read(self, rule: AlertRule, now: datetime, state: Mapping[str, Any]) -> SourceRead:
        result = SourceRead()
        cloud, customer = rule.cloud.root, rule.customer_id.root
        wanted = {c.root for c in rule.conditions.control_ids or []}
        words = await self._summaries(customer, rule.domain_id.root, now)
        previous = state.get("controls")
        known: Mapping[str, Any] = previous if isinstance(previous, dict) else {}
        first_pass = not known
        updated: dict[str, dict[str, Any]] = {}
        for control_id, word in sorted(words.items())[:_MAX_CONTROLS]:
            if wanted and control_id not in wanted:
                continue
            if word not in _RANK:
                continue  # customer_responsibility and unknown words never signal
            before = known.get(control_id)
            last_word = before.get("word") if isinstance(before, dict) else None
            episode = before.get("episode") if isinstance(before, dict) else None
            if word == "evidence_present":
                episode = None
            elif (
                isinstance(last_word, str) and last_word in _RANK and _RANK[word] < _RANK[last_word]
            ):
                episode = format_ts(now)
            updated[control_id] = {"word": word, "episode": episode}
            if first_pass or episode is None or len(result.signals) >= MAX_SIGNALS_PER_RULE:
                continue
            signal = make_signal(
                rule,
                cloud=cloud,
                customer_id=customer,
                domain_id=rule.domain_id.root,
                subject_id=control_canonical_id(cloud, customer, control_id),
                severity="high" if word == "no_evidence" else "medium",
                observed_at=now,
                dedup_key=f"control:{control_id}:{episode}",
                evidence=[("control", control_id)],
            )
            if signal is None:
                result.dropped += 1
                continue
            result.signals.append(signal)
        result.truncated = len(result.signals) >= MAX_SIGNALS_PER_RULE
        if updated != dict(known):
            result.state = {"controls": updated}
        return result
