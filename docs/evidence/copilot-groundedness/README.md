# Copilot groundedness evidence

This folder holds the dated results of the operator-run groundedness measurement of the governed
copilot (PRP-80). Each run lives in a subfolder named for its date, for example `YYYY-MM-DD/`,
with two files:

- `results.json`: per question the id, category, expected outcome and reason, the outcome the
  engine reached, whether the judge passed it and why not; plus the model deployment, region, API
  version, adapter kind, the measured pass rate and the per-category rates.
- `README.md`: the human summary, with the pass rate against the target, a per-category table and
  the failures.

## Target

More than 90 percent of the 100 questions in
`tests/evals/copilot_groundedness/questions.yaml` pass the programmatic judge. This is the
original Phase 3 exit measure. The runner records the pass rate; it does not assert it, so a
result below the target is evidence to act on, not a test failure.

The judge checks structure and provenance: every sentence with a number or a known entity name
carries a citation marker, every citation resolves to a record the tools returned in that turn,
the required records are cited, and refusal questions end in the expected abstain or denied code.
It does not decide whether a cited record supports every detail of a claim.

## How it is produced

Only an operator produces it, with an approved environment and paid model calls. See the
"Groundedness evaluation" section of the copilot runbook (`docs/runbooks/copilot.md`) for the
command and the required `NS_COPILOT_*` variables. The offline run (scripted model, no network)
runs in CI and proves the pipeline; it writes nothing here.

## Status

The live run is **OPEN** until a dated subfolder exists below. Until then no real-model pass rate
has been measured.
