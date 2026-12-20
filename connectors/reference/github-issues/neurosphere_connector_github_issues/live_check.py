"""Operator gate for the GitHub Issues connector's live run (PRP-133 item 7; run by PRP-136).

Refuses (exit 2) unless ``NS_LIVE_APPROVED=1``, a budget statement, an operator-named PRIVATE test
repository (``owner/name``) and an operator handle are given. The approval check is the first
statement of ``main`` and runs before argument parsing, any project import or any network call:
this module imports only ``os``, ``re`` and ``sys`` at top level.

The live run creates ONE issue in that repository through an approved ``ticket_create`` intent,
reads it back by number, then rolls it back (closed with a comment, never deleted). GitHub Issues
calls are not billed; the budget statement still caps the session. This script performs no call
itself: after the gate passes it prints the OPEN checklist. Evidence (issue number, reason codes
and digests only) belongs in ``docs/evidence/G04/github-issues-<stamp>.json``.
Exit codes: 2 REFUSED, 3 OPEN (preconditions met, nothing proven yet).
"""

from __future__ import annotations

import os
import re
import sys

EXIT_REFUSED, EXIT_OPEN = 2, 3
OPEN_CHECKLIST = (
    "repository visibility: confirm the named repository is private before any issue is created",
    "credential: a GitHub App or fine-grained token limited to that repository, Issues read/write",
    "create: one approved ticket_create intent; the issue body equals the approved body",
    "verify: the executor reads the issue back by number and verify matches",
    "body normalisation: confirm GitHub returns the body bytes unchanged (line endings)",
    "search: confirm whether the visible marker line is found with in:body and how soon",
    "rollback: owner-requested undo closes the issue with the comment; nothing is deleted",
    "incident: the TicketRef appears on the incident with the issue link",
    "Government: refused (GitHub is outside the Azure Government boundary)",
)


def main(argv: list[str] | None = None) -> int:
    if os.environ.get("NS_LIVE_APPROVED") != "1":
        print("REFUSED: set NS_LIVE_APPROVED=1; no connection was attempted.")
        return EXIT_REFUSED
    args = list(sys.argv[1:] if argv is None else argv)
    options = dict(zip(args[::2], args[1::2], strict=False))
    budget = options.get("--budget-cap-usd", "")
    repository = options.get("--private-repository", "")
    operator = options.get("--operator", "")
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)?", budget) or float(budget) < 0:
        print("REFUSED: --budget-cap-usd must be a number (0 is allowed: Issues are not billed).")
        return EXIT_REFUSED
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}", repository):
        print("REFUSED: --private-repository must be the operator-named owner/name.")
        return EXIT_REFUSED
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}", operator):
        print("REFUSED: --operator must be a name or handle, not an email address.")
        return EXIT_REFUSED
    print("OPEN: preconditions met; nothing was run or proven.")
    print("The run creates one test issue in the named private repository, then closes it.")
    print("Complete:")
    for item in OPEN_CHECKLIST:
        print(f" - {item}")
    return EXIT_OPEN


if __name__ == "__main__":
    sys.exit(main())
