# Gateway content source: OPEN (not run), PRP-136 item 6

No live step ran and no Azure resource was created for this item. This note is the OPEN record, not a run.

- Cap: USD 25 proposed, USD 0 spent.
- Script: `scripts/gates/gateway_capture_live.py` (PRP-111). It was not started.

Why it did not run (2026-12-28 UTC): the owner did not approve the item in this session. The run needs a billable Standard v2 gateway with message logging and one paid prompt, and the sibling G17 observe gate has not yet seen its gateway log row in two live attempts (`docs/evidence/G17/observe-20261204T204058Z.md`), so the same gap would likely stall this run.

What closes it: an observe run that reads its log row, then an owner approval naming the throwaway gateway, the logging change and the cap.

Whether an APIM gateway works as a content source is unproven. No claim follows from this note.
