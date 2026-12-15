"""Estate connector scaffold for kind purview (PRP-117); PRP-120 builds it."""

from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

DESCRIPTOR: ConnectorDescriptor = not_built_descriptor(
    kind="purview",
    display_name="Microsoft Purview",
    package_dir="purview",
    owner_prp="PRP-120",
    mode="read",
)

__all__ = ["DESCRIPTOR"]
