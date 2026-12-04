import { writeAggregate } from "./axe-aggregate.ts";
import { writePrecheckAggregate } from "./precheck-support.ts";

// Runs once per `playwright test` run, after every worker has finished, and folds the per-test
// a11y records into test-results/a11y/{axe,precheck}-results.json. This used to be a file-level
// test.afterAll in each a11y spec, which also made Playwright keep each of those files (790 of
// ~1,090 e2e tests) in two large shard groups instead of splitting them per test, so the shards
// ran 352/244/221/272 tests. Both writers return early when there are no records.
export default function globalTeardown(): void {
  writeAggregate();
  writePrecheckAggregate();
}
