"""Estate connector scaffold for kind cursor (PRP-117); PRP-123 builds it."""

from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

DESCRIPTOR: ConnectorDescriptor = not_built_descriptor(
    kind="cursor",
    display_name="Cursor",
    package_dir="cursor",
    owner_prp="PRP-123",
    mode="read",
)

__all__ = ["DESCRIPTOR"]
