"""Estate connector scaffold for kind github_issues (PRP-117); PRP-133 builds it."""

from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

DESCRIPTOR: ConnectorDescriptor = not_built_descriptor(
    kind="github_issues",
    display_name="GitHub Issues (ticketing)",
    package_dir="github-issues",
    owner_prp="PRP-133",
    mode="write",
)

__all__ = ["DESCRIPTOR"]
