import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";
import { NAV_EXPECTATIONS, type NavExpectation } from "./nav-expectations";
import {
  askCopilot,
  collectAnswers,
  enforceReason,
  followVia,
  judge,
  mergeDomainResults,
  navLinkPaths,
  useLayoutForWalk,
  WALK_LAYOUTS,
  probePage,
  readBuild,
  readableDomains,
  readSourceStatus,
  restoreSession,
  withDomain,
  writeJson,
  type SourceStates,
  type WalkResult,
} from "./nav-walk-support";

/**
 * PRP-82 item 3, MANUAL gate (see playwright.hosted.config.ts): one signed-in walk over the
 * deployed app. It opens every link of the rendered primary navigation and every route of
 * `src/app/route-manifest.json` (detail routes through their list page) and fails a page that
 * shows a "not configured" message, an error boundary, an API answer outside the page's allowed
 * answers, or an empty state on a page whose source PRP-139 reports as connected.
 *
 * Output (names and counts only), into NS_HOSTED_EVIDENCE_DIR or temp/hosted-demo/evidence:
 *   nav-walk.json  [{route, status, rows_seen, allowed_reason, failures?}]
 *   build.json     {image_tag, served_asset_hash}: deployed image tag + served entry asset hash
 *   copilot.json   one catalog question: outcome, answer length, citation count
 */

const manifest = JSON.parse(
  readFileSync(resolve(process.cwd(), "src/app/route-manifest.json"), "utf8"),
) as { routes: string[] };

interface Prepared {
  readonly domains: readonly string[];
  readonly states: SourceStates | undefined;
}

const results = new Map<string, WalkResult>();
let prepared: Promise<Prepared> | undefined;

/*
 * Playwright starts a new worker after a failed test, which resets module state, and afterAll runs
 * at the end of every worker. Each route result is therefore also kept in a run-scoped file under
 * the repository's gitignored temp/hosted-demo/ (keyed by the runner's pid, which every worker of
 * one run shares) and merged back each time nav-walk.json is written, so the last write holds every
 * route. The file stays out of the evidence directory and is never deleted mid-run.
 */
const RUN_ID = String(process.ppid);
const PARTIAL_DIR = fileURLToPath(new URL("../../../temp/hosted-demo/", import.meta.url));
const PARTIAL_FILE = join(PARTIAL_DIR, `nav-walk-partial-${RUN_ID}.json`);

function loadPartial(): Record<string, WalkResult> {
  if (!existsSync(PARTIAL_FILE)) return {};
  try {
    const data = JSON.parse(readFileSync(PARTIAL_FILE, "utf8")) as {
      run?: string;
      results?: Record<string, WalkResult>;
    };
    return data.run === RUN_ID ? (data.results ?? {}) : {};
  } catch {
    return {};
  }
}

function recordResult(route: string, result: WalkResult): void {
  results.set(route, result);
  const all = { ...loadPartial(), [route]: result };
  mkdirSync(PARTIAL_DIR, { recursive: true });
  writeFileSync(PARTIAL_FILE, JSON.stringify({ run: RUN_ID, results: all }), "utf8");
}

/** Reads the readable domains and the source status once for the whole run. */
function prepare(page: Page): Promise<Prepared> {
  prepared ??= (async () => {
    const domains = await readableDomains(page);
    const states = await readSourceStatus(page);
    return { domains, states };
  })();
  return prepared;
}

/** Answers allowed on a detail route include the ones its list page may cause on the way. */
function withListAnswers(expectation: NavExpectation): NavExpectation {
  const list = expectation.via?.list;
  if (list === undefined) return expectation;
  const listAnswers = NAV_EXPECTATIONS.routes[list]?.answers ?? [];
  return { ...expectation, answers: [...(expectation.answers ?? []), ...listAnswers] };
}

async function walkRoute(page: Page, route: string): Promise<WalkResult> {
  const expectation = NAV_EXPECTATIONS.routes[route];
  if (expectation === undefined) {
    return {
      route,
      status: "fail",
      rows_seen: 0,
      allowed_reason: null,
      failures: ["no expectation for this route in nav-expectations.json"],
    };
  }
  await restoreSession(page);
  const answers = collectAnswers(page);
  const { domains, states } = await prepare(page);
  if (domains.length === 0) {
    return {
      route,
      status: "fail",
      rows_seen: 0,
      allowed_reason: null,
      failures: ["the signed-in user can read no domain"],
    };
  }
  const effective = withListAnswers(expectation);
  // Every domain's result is kept: a failure on one domain fails the route even when another
  // domain renders an allowed empty state.
  const perDomain: WalkResult[] = [];
  for (const domain of domains.slice(0, 4)) {
    // Drop the previous page's in-flight answers before navigating.
    await page.goto("about:blank");
    answers.reset();
    if (expectation.via !== undefined) {
      const { list, link, then } = expectation.via;
      const followed = await followVia(page, list, link, then, domain);
      if (!followed) {
        perDomain.push(
          expectation.allowed === undefined
            ? {
                route,
                status: "fail",
                rows_seen: 0,
                allowed_reason: null,
                failures: [`no link to follow from ${list}`],
              }
            : {
                route,
                status: "pass",
                rows_seen: 0,
                allowed_reason: `no link to follow from ${list} (${expectation.allowed.owner}): ${expectation.allowed.reason}`,
              },
        );
        continue;
      }
    } else {
      await page.goto(withDomain(route, domain));
    }
    const probe = await probePage(page, effective);
    const result = judge(route, effective, probe, answers.take(), states, answers.takeFailed());
    perDomain.push(result);
    if ((result.status === "pass" && result.rows_seen > 0) || expectation.rows === undefined) break;
  }
  return mergeDomainResults(route, perDomain);
}

test.describe("hosted navigation walk", () => {
  test.afterAll(() => {
    // A route whose test died before recording (timeout, crash) is a failure, never a gap.
    // A pass with no rows seen and no recorded reason is turned into a failure here as well.
    const recorded = { ...loadPartial(), ...Object.fromEntries(results) };
    const all = manifest.routes.map((route): WalkResult =>
      enforceReason(
        recorded[route] ?? {
          route,
          status: "fail",
          rows_seen: 0,
          allowed_reason: null,
          failures: ["walk did not finish this route"],
        },
      ),
    );
    try {
      writeJson("nav-walk.json", all);
    } catch (error) {
      // Names and counts only, so the walk's outcome survives a full disk or a bad directory.
      console.error("nav-walk.json was not written; its content follows");
      console.error(JSON.stringify(all));
      throw error;
    }
  });

  // Run once per layout: Briefing and Map open "All pages", Console walks its rail areas. The
  // route walk below runs in the account's own layout (every layout reaches the same routes).
  for (const layoutId of WALK_LAYOUTS) {
    test(`every link in the rendered navigation has an expectation in ${layoutId}`, async ({
      page,
    }) => {
      await restoreSession(page);
      await useLayoutForWalk(page, layoutId);
      await prepare(page);
      await page.goto("/");
      await page.getByRole("navigation", { name: "Primary" }).first().waitFor({ timeout: 30_000 });
      const paths = await navLinkPaths(page, layoutId);
      expect(paths.length).toBeGreaterThan(0);
      // A link outside the manifest or the expectations would escape the walk.
      const unknown = paths.filter(
        (p) => !manifest.routes.includes(p) || NAV_EXPECTATIONS.routes[p] === undefined,
      );
      expect(unknown).toEqual([]);
    });
  }

  for (const route of manifest.routes) {
    test(`route ${route} renders with data or an allowed reason`, async ({ page }) => {
      test.setTimeout(240_000);
      const result = await walkRoute(page, route);
      recordResult(route, result);
      expect(result.failures ?? []).toEqual([]);
    });
  }

  test("build identifier", async ({ page }) => {
    const build = await readBuild(page);
    writeJson("build.json", build);
    expect(
      build.served_asset_hash,
      "the entry asset hash was not found in the served index",
    ).not.toBeNull();
    expect(
      build.image_tag,
      "set NS_HOSTED_IMAGE_TAG to the deployed image tag (letters, digits, . _ -)",
    ).not.toBeNull();
  });

  test("copilot answers one catalog question or says why not", async ({ page }) => {
    test.setTimeout(240_000);
    await restoreSession(page);
    const { domains } = await prepare(page);
    const domain = domains[0];
    expect(domain, "the signed-in user can read no domain").toBeDefined();
    const record = await askCopilot(page, domain ?? "");
    writeJson("copilot.json", record);
    // A disabled assistant is recorded with its typed reason; the evidence validator decides.
    expect(["answered", "disabled", "error", "no_answer"]).toContain(record.outcome);
  });
});
