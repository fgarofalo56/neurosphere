"""Operator gate for the Anthropic Claude connector's live read (PRP-125; run by PRP-136).

Refuses (exit 2) unless ``NS_LIVE_APPROVED=1``, a budget statement, an operator-named Anthropic
organization and an operator handle are given. The approval check is the first statement of
``main`` and runs before argument parsing, any project import or any network call: this module
imports only ``os``, ``re`` and ``sys`` at top level.

This script performs no call itself. After the gate passes it prints the OPEN checklist the
operator must complete with the connector against a Claude Console (or Claude Enterprise)
organization whose admin created the key; evidence (counts and reason codes only, scrubbed)
belongs in ``docs/evidence/G04/anthropic-claude-<stamp>.json``. The analytics and Admin API reads
are documented as free; the budget statement still caps the session.
Exit codes: 2 REFUSED, 3 OPEN (preconditions met, nothing proven yet).
"""

from __future__ import annotations

import os
import re
import sys

EXIT_REFUSED, EXIT_OPEN = 2, 3
OPEN_CHECKLIST = (
    "usage and cost: confirm the beta header is accepted and data_refreshed_at moves",
    "usage and cost: confirm the organization-level rate limit (not documented on the pages read)",
    "inventory: confirm workspaces and API keys list with the Admin API key (Console only)",
    "Claude Code: confirm records arrive for Console-authenticated use; Enterprise is OPEN",
    "compliance (opt-in): confirm read:compliance_activities and the created_at.* filters",
    "Government: refused, no availability documented",
)


def main(argv: list[str] | None = None) -> int:
    if os.environ.get("NS_LIVE_APPROVED") != "1":
        print("REFUSED: set NS_LIVE_APPROVED=1; no connection was attempted.")
        return EXIT_REFUSED
    args = list(sys.argv[1:] if argv is None else argv)
    options = dict(zip(args[::2], args[1::2], strict=False))
    budget = options.get("--budget-cap-usd", "")
    org = options.get("--organization", "")
    operator = options.get("--operator", "")
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)?", budget) or float(budget) <= 0:
        print("REFUSED: --budget-cap-usd must be a number above 0.")
        return EXIT_REFUSED
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,99}", org):
        print("REFUSED: --organization must be the operator-named Anthropic organization.")
        return EXIT_REFUSED
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}", operator):
        print("REFUSED: --operator must be a name or handle, not an email address.")
        return EXIT_REFUSED
    print("OPEN: preconditions met; nothing was run or proven. Complete:")
    for item in OPEN_CHECKLIST:
        print(f" - {item}")
    return EXIT_OPEN


if __name__ == "__main__":
    sys.exit(main())
