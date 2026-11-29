"""The platform-control agent-version grammar, not a second patch language."""

from neurosphere_core.actions.platform_control.agent_version import (
    build_approve_diff,
    build_suspend_diff,
    parse_agent_version_approve_diff,
    parse_agent_version_suspend_diff,
)

__all__ = [
    "build_approve_diff",
    "build_suspend_diff",
    "parse_agent_version_approve_diff",
    "parse_agent_version_suspend_diff",
]
