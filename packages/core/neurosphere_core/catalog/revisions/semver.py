"""SemVer 2.0.0 check for the version label of an AgentVersion (PRP-76 clarification 10).

The pattern is read from the contract's own ``Semver`` type so the two can never disagree. It is
applied with ``re.fullmatch`` and ``re.ASCII`` (the reference expression uses ``\\d``, which
would otherwise accept non-ASCII digits and a trailing newline); that makes ``is_semver``
equal to or marginally stricter than the contract, never looser.
"""

from __future__ import annotations

import re
from typing import Final

from neurosphere_contracts.catalog.v1 import common

__all__ = ["is_semver"]


def _contract_pattern() -> str:
    for item in common.Semver.model_fields["root"].metadata:
        pattern = getattr(item, "pattern", None)
        if isinstance(pattern, str):
            return pattern
    raise RuntimeError("the contract Semver type declares no pattern")  # pragma: no cover


_PATTERN: Final = re.compile(_contract_pattern().removeprefix("^").removesuffix("$"), re.ASCII)
_MAX_LENGTH: Final = 128


def is_semver(value: str) -> bool:
    """True when ``value`` is a Semantic Version 2.0.0 string (pre-release and build allowed)."""
    return (
        isinstance(value, str)  # pyright: ignore[reportUnnecessaryIsInstance]
        and len(value) <= _MAX_LENGTH
        and _PATTERN.fullmatch(value) is not None
    )
