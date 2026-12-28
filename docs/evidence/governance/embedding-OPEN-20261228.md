# Embedding endpoint and hybrid search: OPEN (not run), PRP-136 item 17

No live step ran, no embedding deployment was created and no paid call was made. This note is the OPEN record, not a run.

- Cap: USD 10 proposed, USD 0 spent.

Why it did not run (2026-12-28 UTC): the owner did not approve the item in this session. Two facts weighed against it. PRP-135 (merged, PR 686) ships only the offline evaluation with the fixture provider (`tests/evals/semantic_retrieval/`), so there is no live script and the run would be a manual procedure. And the embedding spend caps are enforced per API process (issue 687), so a deployment with more than one replica can exceed them.

What closes it: issue 687, or a run pinned to one API replica with low item caps; an owner-approved embedding deployment inside the deployment's own boundary; then lexical against hybrid on the PRP-80 retrieval questions with real embeddings.

Hybrid search with real embeddings is unproven. The offline result under `docs/evidence/semantic-retrieval/` is not a live result.
