# G17 APIM manage: OPEN (not run), PRP-64 item 3

No live step ran and no Azure resource was created for this item; this note is the OPEN record, not a run.

Why it did not run (2026-12-05):

- The script drives the product's action path against a running NeuroSphere API and its worker, and its
  `mcp-call` step needs a real Entra token and a throwaway streamable-HTTP echo backend that the Standard v2
  gateway can reach over the internet. The only API available in this session was a host process over the local
  emulators with a development token issuer; it cannot supply an Entra token and its backend is not reachable
  from Azure.
- The sibling observe gate has not yet produced the gateway log row in two live attempts (see
  `observe-20261204T204058Z.md`), which the manage inventory and diff steps also rely on.
- A billable Standard v2 gateway run that is known to stall at those steps would not add evidence.

What closes it: a hosted or otherwise Entra-authenticated API with `NS_APIM_ENABLED=true` and the worker
running, a Grant and an McpServer catalog entity, two operator tokens, an internet-reachable echo backend
(`--print-echo-server` prints one), an observe run that observes its log row, and a new operator approval
naming the cap (proposed USD 40).

No claim about APIM manage mode follows from this note.
