"""Estate connector scaffold for kind unity_catalog (PRP-117); PRP-121 builds it."""

from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

DESCRIPTOR: ConnectorDescriptor = not_built_descriptor(
    kind="unity_catalog",
    display_name="Databricks Unity Catalog",
    package_dir="unity-catalog",
    owner_prp="PRP-121",
    mode="read",
)

__all__ = ["DESCRIPTOR"]
