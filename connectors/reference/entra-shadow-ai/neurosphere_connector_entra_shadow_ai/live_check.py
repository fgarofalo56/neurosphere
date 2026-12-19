"""Operator gate for the Entra shadow-AI connector's live read (PRP-126; run by PRP-136).

Refuses (exit 2) unless ``NS_LIVE_APPROVED=1``, an operator-named tenant, an operator handle and
``--aggregates-only yes`` are given. The approval check is the first statement of ``main`` and runs
before argument parsing, any project import or any network call: this module imports only ``os``,
``re`` and ``sys`` at top level.

This script performs no call itself. Sign-in data is personal data in the customer's tenant: the
live run prints and files aggregates only (counts per application and day, reason codes), never a
user, IP address or device. Evidence belongs in ``docs/evidence/G04/entra-shadow-ai-<stamp>.json``.
Exit codes: 2 REFUSED, 3 OPEN (preconditions met, nothing proven yet).
"""

from __future__ import annotations

import os
import re
import sys

EXIT_REFUSED, EXIT_OPEN = 2, 3
OPEN_CHECKLIST = (
    "sign-ins: grant AuditLog.Read.All (application, admin consent) to the read-only app",
    "sign-ins: confirm the createdDateTime range filter, paging and the tenant's retention",
    "consent: grant Directory.Read.All; confirm servicePrincipals(appId=...) and the grant list",
    "Government: repeat on graph.microsoft.us in a US Gov L4 tenant (stays OPEN until run)",
    "cloud-app discovery: not built (Graph beta only); nothing to run",
)


def main(argv: list[str] | None = None) -> int:
    if os.environ.get("NS_LIVE_APPROVED") != "1":
        print("REFUSED: set NS_LIVE_APPROVED=1; no connection was attempted.")
        return EXIT_REFUSED
    args = list(sys.argv[1:] if argv is None else argv)
    options = dict(zip(args[::2], args[1::2], strict=False))
    tenant = options.get("--tenant", "")
    operator = options.get("--operator", "")
    if not re.fullmatch(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", tenant):
        print("REFUSED: --tenant must be the operator-named tenant id.")
        return EXIT_REFUSED
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{1,127}", operator):
        print("REFUSED: --operator must be a name or handle, not an email address.")
        return EXIT_REFUSED
    if options.get("--aggregates-only") != "yes":
        print("REFUSED: pass --aggregates-only yes; the live run prints counts only.")
        return EXIT_REFUSED
    print("OPEN: preconditions met; nothing was run or proven. Only aggregates may be printed.")
    for item in OPEN_CHECKLIST:
        print(f" - {item}")
    return EXIT_OPEN


if __name__ == "__main__":
    sys.exit(main())
