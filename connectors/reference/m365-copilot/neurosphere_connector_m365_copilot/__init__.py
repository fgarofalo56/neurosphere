"""Estate connector scaffold for kind m365_copilot (PRP-117); PRP-122 builds it."""

from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

DESCRIPTOR: ConnectorDescriptor = not_built_descriptor(
    kind="m365_copilot",
    display_name="Microsoft 365 Copilot and Copilot Studio",
    package_dir="m365-copilot",
    owner_prp="PRP-122",
    mode="read",
)

__all__ = ["DESCRIPTOR"]
