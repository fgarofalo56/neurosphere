"""Operator gate for the GitHub Copilot connector's live read (PRP-123; run by PRP-136).

Refuses (exit 2) unless ``NS_LIVE_APPROVED=1``, a budget statement and an operator-named GitHub
organization are given. The approval check is the first statement of ``main`` and runs before
argument parsing, any project import or any network call: this module imports only ``os``, ``re``
and ``sys`` at top level.

This script performs no call itself. After the gate passes it prints the OPEN checklist the
operator must complete with the connector against an organization that holds Copilot Business or
Enterprise; evidence (counts and reason codes only, scrubbed) belongs in
``docs/evidence/G04/github-copilot-<stamp>.json``.
Exit codes: 2 REFUSED, 3 OPEN (preconditions met, nothing proven yet).
"""

from __future__ import annotations

import os
import re
import sys

EXIT_REFUSED, EXIT_OPEN = 2, 3
OPEN_CHECKLIST = (
    "seats: confirm the read:org token reads the listing and the fine-grained permission needed",
    "usage: confirm the report file format and the download link host (githubusercontent.com)",
    "usage: confirm latency, the 204 case and the Copilot usage metrics policy requirement",
    "audit events: not built (timestamp unit, phrase filter and plan unverified)",
    "GitHub Enterprise Server and GHE.com availability: not verified, refused",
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
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}", org):
        print("REFUSED: --organization must be the operator-named GitHub organization.")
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
