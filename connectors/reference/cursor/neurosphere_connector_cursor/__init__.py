"""Cursor estate connector (kind ``cursor``): a recorded GAP, not built (PRP-123).

No official, non-redirected Cursor documentation of an admin or analytics API was found on
2026-12-19 (``docs/connectors/verification/cursor.md``), so this package calls no vendor and makes
no network request. Nothing here scrapes, automates a browser or guesses an endpoint.
"""

from dataclasses import replace

from neurosphere_connector import ConnectorDescriptor, not_built_descriptor

__all__ = ["DESCRIPTOR", "NOT_BUILT_REASON"]

NOT_BUILT_REASON = (
    "No verifiable official documentation found (docs URL redirects off-domain); "
    "recorded 2026-12-19."
)

DESCRIPTOR: ConnectorDescriptor = replace(
    not_built_descriptor(
        kind="cursor",
        display_name="Cursor",
        package_dir="cursor",
        owner_prp="PRP-123",
        mode="read",
    ),
    not_built_reason=NOT_BUILT_REASON,
)
