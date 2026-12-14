"""Estate connector scaffold for kind github_copilot (PRP-117); PRP-123 builds it."""

from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

DESCRIPTOR: ConnectorDescriptor = not_built_descriptor(
    kind="github_copilot",
    display_name="GitHub Copilot",
    package_dir="github-copilot",
    owner_prp="PRP-123",
    mode="read",
)

__all__ = ["DESCRIPTOR"]
