"""``NS_WORKER_ROLES`` parsing: the role names, ``all`` expansion and refusal of unknown roles."""

from __future__ import annotations

from typing import Final

__all__ = [
    "ALL_ROLES_KEYWORD",
    "ROLE_NAMES",
    "PlatformBackendMissingError",
    "RoleConfigError",
    "UnknownRoleError",
    "parse_roles",
]

ALL_ROLES_KEYWORD: Final = "all"

#: The wire contract roles, in start order (PRP-29). ``all`` expands to exactly this tuple.
ROLE_NAMES: Final[tuple[str, ...]] = (
    "ingestion",
    "projections",
    "aggregates",
    "actions",
    "hitl_timers",
    "lifecycle",
    "recommendations",
    "evaluation",
    "gateway_poll",
    "foundry_discovery",
    "billing_export",
    "detections",
    "azure_monitor_ai",
    "policy_eval",
    "notifications",
    "connector_runner",
    "budget_eval",
    "alerting",
    "attestation",
)


class UnknownRoleError(ValueError):
    """``NS_WORKER_ROLES`` names a role that does not exist: the process refuses to start."""

    def __init__(self, unknown: tuple[str, ...]) -> None:
        super().__init__(
            f"unknown worker role(s): {', '.join(unknown)}; "
            f"valid roles are {', '.join(ROLE_NAMES)} or '{ALL_ROLES_KEYWORD}'"
        )
        self.unknown = unknown


class RoleConfigError(Exception):
    """A configured role cannot be built because its settings are missing or invalid.

    Terminal for that role (not retried): the role is reported ``failed`` with ``reason`` and
    readiness stays false, while the other roles keep running. ``reason`` is a machine code.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class PlatformBackendMissingError(RoleConfigError):
    """The active ``NS_PLATFORM`` has no backend for a port the configured role needs.

    Unlike other config errors the whole worker process exits non-zero (PRP-88 clarification 15):
    a worker must never run half its roles on a platform it cannot serve. ``code`` is the
    ``capability_unavailable`` taxonomy code that the structured log line carries.
    """

    code = "capability_unavailable"

    def __init__(self, reason: str = "platform_backend_missing") -> None:
        super().__init__(reason)


def parse_roles(raw: str | None) -> tuple[str, ...]:
    """The roles to run, de-duplicated in canonical order.

    ``None``/blank -> ``()`` (idle). ``all`` expands to every role in
    :data:`ROLE_NAMES`. Any unknown name raises :class:`UnknownRoleError` (nothing is started).
    """
    if raw is None or not raw.strip():
        return ()
    names = [part.strip().lower() for part in raw.split(",") if part.strip()]
    unknown = tuple(
        dict.fromkeys(n for n in names if n != ALL_ROLES_KEYWORD and n not in ROLE_NAMES)
    )
    if unknown:
        raise UnknownRoleError(unknown)
    wanted = set(names)
    if ALL_ROLES_KEYWORD in wanted:
        wanted.update(ROLE_NAMES)
    return tuple(role for role in ROLE_NAMES if role in wanted)
