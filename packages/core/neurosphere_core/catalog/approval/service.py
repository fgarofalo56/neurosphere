"""Approval presentation is derived; only the platform-control worker writes entities."""

from typing import Any

from neurosphere_contracts.catalog.v1.agent_version import AgentVersion


def approval_block(entity: AgentVersion) -> dict[str, Any]:
    """An existing version with no approval block remains not_required."""
    return (
        {"state": "not_required"}
        if entity.approval is None
        else entity.approval.model_dump(mode="json")
    )
