"""The ``SignalSource`` protocol and the shared signal checks (PRP-132 item 2).

A source reads ONE store read-only, for ONE rule: the rule's customer and domain are the only
partition it may read (clarification 3: a system caller, so the adapter itself is the scope
boundary). Every record it turns into a signal is checked again here:

* cloud, customer and domain equal the rule's (anything else is dropped and counted as
  ``signal_out_of_scope``: it never reaches an incident);
* the subject and every affected id are canonical ids of the rule's cloud and customer;
* evidence refs match the contract's opaque evidence-id grammar.

A signal carries ids, a severity hint and a time only. No amount, title, prompt, note or any
other field of the source record is copied, so a credential-shaped string in a source record
cannot reach an incident, a timeline entry or a notification.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Protocol, runtime_checkable

from neurosphere_core.incidents.models import (
    LINK_KINDS,
    SEVERITY_ORDER,
    AlertRule,
    AlertSignal,
    severity_at_least,
)

__all__ = [
    "MAX_SIGNALS_PER_RULE",
    "OUT_OF_SCOPE",
    "SignalSource",
    "SourceRead",
    "canonical_in_rule",
    "make_signal",
]

MAX_SIGNALS_PER_RULE: Final = 500
OUT_OF_SCOPE: Final = "signal_out_of_scope"
SOURCE_UNAVAILABLE: Final = "signal_source_unavailable"
SOURCE_NOT_WIRED: Final = "signal_source_not_wired"
_CANONICAL: Final = re.compile(
    r"^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._/=-]+$"
)
_EVIDENCE: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/=-]{0,255}$")
_DEDUP: Final = re.compile(r"^[A-Za-z0-9._:/=>-]{1,300}$")


@dataclass(slots=True)
class SourceRead:
    """What one source returned for one rule: bounded signals, drop counts and new state."""

    signals: list[AlertSignal] = field(default_factory=list)
    dropped: int = 0
    truncated: bool = False
    #: Replacement for the rule's evaluation state (``None``: unchanged).
    state: dict[str, Any] | None = None
    reason: str | None = None


@runtime_checkable
class SignalSource(Protocol):
    """One signal source. ``state`` is the rule's stored evaluation state (read only here)."""

    @property
    def source(self) -> str: ...

    async def read(
        self, rule: AlertRule, now: datetime, state: Mapping[str, Any]
    ) -> SourceRead: ...


def canonical_in_rule(value: object, rule: AlertRule) -> bool:
    return (
        isinstance(value, str)
        and len(value) <= 512
        and _CANONICAL.fullmatch(value) is not None
        and value.startswith(f"{rule.cloud.root}:{rule.customer_id.root}:")
    )


def make_signal(
    rule: AlertRule,
    *,
    cloud: object,
    customer_id: object,
    domain_id: object,
    subject_id: object,
    severity: object,
    observed_at: datetime,
    dedup_key: str,
    evidence: Sequence[tuple[str, object]],
    affected: Sequence[object] = (),
) -> AlertSignal | None:
    """A checked signal, or ``None`` when the record is outside the rule or malformed."""
    if (
        cloud != rule.cloud.root
        or customer_id != rule.customer_id.root
        or domain_id != rule.domain_id.root
    ):
        return None
    if subject_id is not None and not canonical_in_rule(subject_id, rule):
        return None
    if not isinstance(severity, str) or severity not in SEVERITY_ORDER:
        return None
    if not severity_at_least(severity, rule.conditions.min_severity.root):
        return None
    if not _DEDUP.fullmatch(dedup_key):
        return None
    refs: list[tuple[str, str]] = []
    for kind, ref in evidence:
        if kind not in LINK_KINDS or not isinstance(ref, str) or not _EVIDENCE.fullmatch(ref):
            return None
        refs.append((kind, ref))
    return AlertSignal(
        source=rule.source,
        cloud=rule.cloud.root,
        customer_id=rule.customer_id.root,
        domain_id=rule.domain_id.root,
        subject_id=subject_id if isinstance(subject_id, str) else None,
        severity=severity,
        observed_at=observed_at,
        dedup_key=dedup_key,
        evidence=tuple(refs),
        affected_entity_ids=tuple(str(a) for a in affected if canonical_in_rule(a, rule)),
    )
