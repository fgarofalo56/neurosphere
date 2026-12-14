"""Estate connector scaffold for kind openai_enterprise (PRP-117); PRP-124 builds it."""

from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

DESCRIPTOR: ConnectorDescriptor = not_built_descriptor(
    kind="openai_enterprise",
    display_name="ChatGPT Enterprise",
    package_dir="openai-enterprise",
    owner_prp="PRP-124",
    mode="read",
)

__all__ = ["DESCRIPTOR"]
