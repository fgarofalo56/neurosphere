"""Estate connector scaffold for kind anthropic_claude (PRP-117); PRP-125 builds it."""

from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

DESCRIPTOR: ConnectorDescriptor = not_built_descriptor(
    kind="anthropic_claude",
    display_name="Anthropic Claude",
    package_dir="anthropic-claude",
    owner_prp="PRP-125",
    mode="read",
)

__all__ = ["DESCRIPTOR"]
