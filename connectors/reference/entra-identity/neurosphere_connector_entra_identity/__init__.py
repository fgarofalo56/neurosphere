"""Estate connector scaffold for kind entra_identity (PRP-117); PRP-118 builds it."""

from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

DESCRIPTOR: ConnectorDescriptor = not_built_descriptor(
    kind="entra_identity",
    display_name="Entra identity",
    package_dir="entra-identity",
    owner_prp="PRP-118",
    mode="read",
)

__all__ = ["DESCRIPTOR"]
