# Unity Catalog read and lineage push-back: OPEN (not run), PRP-136 item 9

No live step ran, no workspace was contacted and no warehouse was started. This note is the OPEN record, not a run.

- Cap: USD 10 proposed, USD 0 spent.

Read (PRP-121 `unity_catalog` connector): OPEN (not run). The owner did not approve a workspace for this session (2026-12-28 UTC). PRP-121 ships no live script, so the read is a manual procedure through the connector runner.

Lineage push-back: OPEN (blocked). The verified Unity external-lineage REST transport is not delivered (issue 593), so there is nothing to dry-run or push.

What closes it: for the read, an owner-named Azure Databricks workspace in Commercial with read privileges granted to the worker identity; for the push, issue 593 and then a separate approval for one synthetic edge on a throwaway catalog.

Government: OPEN, not built.
