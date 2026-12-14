"""Estate connector scaffold for kind entra_shadow_ai (PRP-117); PRP-126 builds it."""

from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

DESCRIPTOR: ConnectorDescriptor = not_built_descriptor(
    kind="entra_shadow_ai",
    display_name="Entra shadow AI discovery",
    package_dir="entra-shadow-ai",
    owner_prp="PRP-126",
    mode="read",
)

__all__ = ["DESCRIPTOR"]
