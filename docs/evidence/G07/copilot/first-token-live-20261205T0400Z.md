# Copilot first-token timing against a live provider (PRP-64 item 12): NOT MET

- Run at: 2026-12-05 (UTC), operator-approved (PRP-64 item 12), cap USD 5; actual cost not measured.
- Method: manual measurement (no live variant of `tests/e2e/copilot/test_first_token.py` exists). A script
  posted 20 messages one conversation each, 12 seconds apart, alternating two questions that reach a model
  answer (q4 and q3 of item 10), and timed send to the first `progress` event and to the first `token` event
  on the HTTP stream. Same setup as `live-turn-20261205T0400Z.md` (host API, dev token issuer, demo-world,
  `gpt-4.1-mini` Global Standard in centralus, 30 requests per minute limit).
- Provider region: centralus. Deployment kind: Global Standard, approved endpoint, key auth disabled.
- Judge delay: not a separate judge; the engine verifies the whole answer (citations against tool results)
  before streaming, so the first `token` arrives with the finished answer (first token time equals total time).
  Provider time is included. The earlier 119-140 ms figure excluded provider time and is not reused.

## Result

| Measure | Value |
|---|---|
| Turns | 20 |
| Turns that produced a token | 7 (answered) |
| Other outcomes | 12 abstained (answer withheld because it cited nothing returned or no record), 1 error (`dependency_transient`) |
| First `progress` event | p50 0.15 s, p95 0.33 s (n = 20) |
| First `token` event | p50 12.57 s, p95 15.08 s, min 10.34 s, max 15.08 s (n = 7) |
| PRD target (`docs/PRD.md:50`) | 3 s |
| **Verdict** | **NOT MET**: first token is 3 to 5 times the target with this model and engine path |

## What this shows, and what it does not

First token is bounded by the whole model-and-verify turn, not by streaming. n = 7 token turns is small, and
p95 of 7 samples is its maximum. The questions were chosen because they answer, which does not bias latency
but means this is not a mix of real traffic. Another model, a larger quota, streaming before verification or
a different tool path could change the figure. It is not a hosted measurement and says nothing about
Government. The high abstention rate (12 of 20 withheld) is a quality finding for a follow-up.
