"""ChatGPT Enterprise estate connector (kind ``openai_enterprise``): not built (PRP-124).

On 2026-12-19 the documentation showed a Compliance API for ChatGPT Enterprise and Edu workspaces
but no endpoint path, and no ChatGPT Enterprise usage or custom GPT inventory API
(``docs/connectors/verification/openai-enterprise.md``). So this package calls no vendor and makes
no network call. Nothing here guesses an endpoint, asks for the conversation-messages
permission, or relabels the OpenAI API platform usage API as ChatGPT Enterprise usage.
"""

from dataclasses import replace

from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

__all__ = ["DESCRIPTOR", "NOT_BUILT_REASON"]

NOT_BUILT_REASON = (
    "Compliance API documented but its endpoint paths are unverified; "
    "no ChatGPT Enterprise usage API found; recorded 2026-12-19."
)

DESCRIPTOR: ConnectorDescriptor = replace(
    not_built_descriptor(
        kind="openai_enterprise",
        display_name="ChatGPT Enterprise",
        package_dir="openai-enterprise",
        owner_prp="PRP-124",
        mode="read",
    ),
    not_built_reason=NOT_BUILT_REASON,
)
