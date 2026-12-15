"""Capture options: explicit options win over the environment; the default is off."""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from neurosphere_core.classification import PartKind

__all__ = [
    "ALL_PARTS",
    "ENV_CAPTURE_DOMAIN_ID",
    "ENV_CAPTURE_ENABLED",
    "CaptureOptions",
    "configure",
    "resolve",
]

ENV_CAPTURE_ENABLED: Final = "NS_AGENT_CAPTURE_ENABLED"
ENV_CAPTURE_DOMAIN_ID: Final = "NS_AGENT_CAPTURE_DOMAIN_ID"

#: Every content part, in wire order.
ALL_PARTS: Final[tuple[PartKind, ...]] = (
    "prompt",
    "response",
    "tool_input",
    "tool_output",
    "system_instructions",
)


@dataclass(frozen=True, slots=True)
class CaptureOptions:
    """What the application opts in to.

    ``parts`` limits what may be sent; the server's policy can only narrow it further.
    ``domain_id`` falls back to ``NS_AGENT_CAPTURE_DOMAIN_ID``. ``source_id`` is needed only when
    the producer credential covers more than one source. Raises ``ValueError`` for an unknown part.
    """

    enabled: bool = False
    parts: Iterable[str] = ALL_PARTS
    domain_id: str | None = None
    source_id: str | None = None

    def __post_init__(self) -> None:
        chosen = frozenset([self.parts] if isinstance(self.parts, str) else self.parts)
        if not chosen <= frozenset(ALL_PARTS):
            raise ValueError(f"parts must be chosen from: {', '.join(ALL_PARTS)}")
        object.__setattr__(self, "parts", tuple(p for p in ALL_PARTS if p in chosen))


_configured: CaptureOptions | None = None


def configure(options: CaptureOptions | None) -> None:
    """Set the options for this process; ``None`` goes back to the environment."""
    global _configured
    _configured = options


def resolve() -> CaptureOptions:
    """The options in force now. Only the word ``true`` (any case) in the environment enables."""
    options = _configured
    if options is None:
        enabled = os.environ.get(ENV_CAPTURE_ENABLED, "").strip().lower() == "true"
        options = CaptureOptions(enabled=enabled)
    return CaptureOptions(
        enabled=options.enabled is True,
        parts=options.parts,
        domain_id=options.domain_id or os.environ.get(ENV_CAPTURE_DOMAIN_ID) or None,
        source_id=options.source_id or None,
    )
