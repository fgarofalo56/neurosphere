import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import type { Page, Response } from "@playwright/test";
import { SESSION_STORAGE_FILE } from "../../playwright.hosted.config";
import type { NavExpectation, SourceKey } from "./nav-expectations";

/**
 * PRP-82 item 3: helpers of the signed-in navigation walk. Everything written to disk is a name
 * or a count: no host, no id, no token and no answer text.
 */

export type SourceState = "not_connected" | "connected_no_data" | "connected" | "failing";
export type SourceStates = Readonly<Partial<Record<SourceKey, SourceState>>>;

export interface WalkResult {
  readonly route: string;
  readonly status: "pass" | "fail";
  readonly rows_seen: number;
  readonly allowed_reason: string | null;
  /** Names and counts only, one per failed rule. Absent on a pass. */
  readonly failures?: readonly string[];
}

export interface ApiAnswer {
  readonly method: string;
  readonly path: string;
  readonly status: number;
}

/** Output directory: `NS_HOSTED_EVIDENCE_DIR`, else `temp/hosted-demo/evidence` (gitignored). */
export function outputDir(): string {
  const fromEnv = process.env["NS_HOSTED_EVIDENCE_DIR"];
  if (fromEnv !== undefined && fromEnv !== "") return resolve(fromEnv);
  return fileURLToPath(new URL("../../../temp/hosted-demo/evidence", import.meta.url));
}

export function writeJson(name: string, value: unknown): void {
  const dir = outputDir();
  mkdirSync(dir, { recursive: true });
  writeFileSync(resolve(dir, name), `${JSON.stringify(value, null, 2)}\n`, "utf8");
}

/** Replays the saved MSAL `sessionStorage` (when a dump exists) into each new document. */
export async function restoreSession(page: Page): Promise<void> {
  if (!existsSync(SESSION_STORAGE_FILE)) return;
  const entries = JSON.parse(readFileSync(SESSION_STORAGE_FILE, "utf8")) as Record<string, string>;
  await page.addInitScript((saved: Record<string, string>) => {
    for (const [key, value] of Object.entries(saved)) {
      if (window.sessionStorage.getItem(key) === null) window.sessionStorage.setItem(key, value);
    }
  }, entries);
}

/** Drops anything id-shaped from an API path so a failure message carries names only. */
export function redactPath(path: string): string {
  return path
    .split("/")
    .map((segment) =>
      segment.length >= 20 || /^[0-9a-f]{8}-[0-9a-f-]{27}$/i.test(segment) ? ":id" : segment,
    )
    .join("/");
}

export interface FailedRequest {
  readonly method: string;
  readonly path: string;
  /** The network error class only (for example `net::ERR_CONNECTION_RESET`). */
  readonly error: string;
}

/**
 * Collects every `/api/` answer and failed request the page sees; `take()` returns and clears the
 * answers, `takeFailed()` the failed requests, `reset()` drops both (call it before a navigation
 * so an in-flight answer of the previous page is not attributed to the next one).
 */
export function collectAnswers(page: Page): {
  take: () => ApiAnswer[];
  takeFailed: () => FailedRequest[];
  reset: () => void;
} {
  let seen: ApiAnswer[] = [];
  let failed: FailedRequest[] = [];
  page.on("requestfailed", (request) => {
    const url = new URL(request.url());
    if (!url.pathname.startsWith("/api/")) return;
    failed.push({
      method: request.method(),
      path: url.pathname,
      error: request.failure()?.errorText ?? "unknown",
    });
  });
  page.on("response", (response: Response) => {
    const url = new URL(response.url());
    if (!url.pathname.startsWith("/api/")) return;
    seen.push({
      method: response.request().method(),
      path: url.pathname,
      status: response.status(),
    });
  });
  return {
    take: () => {
      const out = seen;
      seen = [];
      return out;
    },
    takeFailed: () => {
      const out = failed;
      failed = [];
      return out;
    },
    reset: () => {
      seen = [];
      failed = [];
    },
  };
}

const STATE_VALUES: readonly string[] = [
  "not_connected",
  "connected_no_data",
  "connected",
  "failing",
];
const SOURCE_VALUES: readonly string[] = [
  "foundry",
  "apim_gateway",
  "billing",
  "azure_monitor_telemetry",
];

/** Keeps only known source keys and states from a `GET /api/v1/sources/status` body. */
export function parseSourceStatus(body: unknown): SourceStates | undefined {
  const sources = (body as { sources?: unknown } | null)?.sources;
  if (!Array.isArray(sources)) return undefined;
  const out: Partial<Record<SourceKey, SourceState>> = {};
  for (const entry of sources as { source?: unknown; state?: unknown }[]) {
    if (
      typeof entry.source === "string" &&
      typeof entry.state === "string" &&
      SOURCE_VALUES.includes(entry.source) &&
      STATE_VALUES.includes(entry.state)
    ) {
      out[entry.source as SourceKey] = entry.state as SourceState;
    }
  }
  return out;
}

/**
 * Reads `GET /api/v1/sources/status` once. The browser is the only holder of the session, so the
 * request is made from the page: first with the access token from the replayed MSAL cache (it
 * never leaves the page), then, when the cache is not readable, by waiting for the app's own call.
 */
export async function readSourceStatus(page: Page): Promise<SourceStates | undefined> {
  const sniffed = page
    .waitForResponse((r) => r.url().includes("/api/v1/sources/status") && r.status() === 200, {
      timeout: 20_000,
    })
    .then(async (r) => parseSourceStatus(await r.json()))
    .catch(() => undefined);
  await page.goto("/");
  const direct = await page.evaluate(async () => {
    for (let i = 0; i < window.sessionStorage.length; i += 1) {
      const key = window.sessionStorage.key(i);
      const raw = key === null ? null : window.sessionStorage.getItem(key);
      if (raw === null || !raw.includes("AccessToken")) continue;
      try {
        const cred = JSON.parse(raw) as { credentialType?: string; secret?: string };
        if (cred.credentialType !== "AccessToken" || typeof cred.secret !== "string") continue;
        const answer = await fetch("/api/v1/sources/status", {
          headers: { Authorization: `Bearer ${cred.secret}` },
        });
        if (answer.ok) return (await answer.json()) as unknown;
      } catch {
        // Not a readable cache entry; try the next one.
      }
    }
    return undefined;
  });
  return parseSourceStatus(direct) ?? (await sniffed);
}

const NOT_CONFIGURED = /not configured|not available in this deployment/i;

export interface PageProbe {
  readonly rows: number;
  readonly emptyMarkers: number;
  readonly sourceAware: boolean;
  readonly notConfigured: boolean;
  readonly errorBoundary: boolean;
  readonly hasHeading: boolean;
  /** False when the network never went idle: the page was read while still loading. */
  readonly settled: boolean;
  /** False when the page's `content` test id never rendered; true when none is expected. */
  readonly hasContent: boolean;
}

/** Reads what the page shows once it has settled. */
export async function probePage(page: Page, expectation: NavExpectation): Promise<PageProbe> {
  const h1 = page.locator("main h1").first();
  const hasHeading = await h1
    .waitFor({ timeout: 30_000 })
    .then(() => true)
    .catch(() => false);
  const settled = await page
    .waitForLoadState("networkidle", { timeout: 20_000 })
    .then(() => true)
    .catch(() => false);
  const hasContent =
    expectation.content === undefined ||
    (await page
      .getByTestId(expectation.content)
      .first()
      .waitFor({ timeout: 15_000 })
      .then(() => true)
      .catch(() => false));
  const settle = [
    "[data-slot='empty-state']",
    "[data-testid='error-state']",
    ...(expectation.rows === undefined ? [] : [`[data-testid='${expectation.rows}']`]),
    ...(expectation.empty === undefined ? [] : [`[data-testid='${expectation.empty}']`]),
  ].join(", ");
  // A timeout here is not swallowed into a pass: the row and empty-marker rules in `judge` fail
  // zero rows without a marker unless the entry records why.
  if (expectation.rows !== undefined) {
    await page
      .locator(settle)
      .first()
      .waitFor({ timeout: 15_000 })
      .catch(() => undefined);
  }
  const main = page.locator("main").first();
  const text = (await main.count()) === 0 ? "" : await main.innerText();
  const rows =
    expectation.rows === undefined ? 0 : await page.getByTestId(expectation.rows).count();
  const emptyCount =
    (await page.locator("[data-slot='empty-state']").count()) +
    (expectation.empty === undefined ? 0 : await page.getByTestId(expectation.empty).count());
  const sourceAware =
    (await page
      .locator(
        "[data-testid='source-status-detail'], [data-testid='source-status-admin-link'], [data-testid='source-status-ask-admin']",
      )
      .count()) > 0;
  const boundary =
    text.includes("Something went wrong") || (await page.getByTestId("error-state").count()) > 0;
  return {
    rows,
    emptyMarkers: emptyCount,
    sourceAware,
    notConfigured: NOT_CONFIGURED.test(text),
    errorBoundary: boundary,
    hasHeading,
    settled,
    hasContent,
  };
}

/** Applies the walk's failure rules to one settled page. Pure: the unit of the rule set. */
export function judge(
  route: string,
  expectation: NavExpectation,
  probe: PageProbe,
  answers: readonly ApiAnswer[],
  states: SourceStates | undefined,
  failedRequests: readonly FailedRequest[] = [],
): WalkResult {
  const failures: string[] = [];
  const reasons: string[] = [];
  const allowed = expectation.allowed;

  // A request the browser aborted itself (navigation or unmount) is noise; anything else is not.
  for (const failed of failedRequests.filter((f) => !f.error.includes("ERR_ABORTED"))) {
    failures.push(`API ${failed.method} ${redactPath(failed.path)} failed (${failed.error})`);
  }

  if (!probe.hasHeading) failures.push("no page heading rendered");
  if (probe.errorBoundary) failures.push("error boundary or error state shown");
  if (!probe.settled) failures.push("page never settled (network not idle), so it was not judged");
  if (!probe.hasContent) failures.push(`no ${String(expectation.content)} content rendered`);

  if (probe.notConfigured) {
    if (allowed?.not_configured === true) {
      reasons.push(`not-configured message allowed (${allowed.owner}): ${allowed.reason}`);
    } else {
      failures.push('page shows a "not configured" or "not available in this deployment" message');
    }
  }

  for (const answer of answers.filter((a) => a.status >= 400)) {
    // Issue 560: no page may cause a 5xx. A feature that is off answers 200 with a stated
    // reason, so a 5xx is always a failing dependency and no expectation can excuse it.
    if (answer.status >= 500) {
      failures.push(
        `API ${answer.method} ${redactPath(answer.path)} answered ${String(answer.status)} (a 5xx is never allowed)`,
      );
      continue;
    }
    const match = (expectation.answers ?? []).find(
      (e) => e.status === answer.status && answer.path.startsWith(e.path_prefix),
    );
    if (match === undefined) {
      failures.push(
        `API ${answer.method} ${redactPath(answer.path)} answered ${String(answer.status)}`,
      );
    } else {
      reasons.push(`API ${String(answer.status)} allowed (${match.owner}): ${match.reason}`);
    }
  }

  const empty = probe.emptyMarkers > 0 && probe.rows === 0;
  const sources = expectation.sources ?? [];
  if (empty) {
    if (sources.length > 0) {
      if (states === undefined) {
        failures.push("empty state shown and the source status could not be read");
      } else {
        const own = sources.map((s) => ({ source: s, state: states[s] }));
        const bad = own.filter((s) => s.state === "connected" || s.state === "failing");
        const unknown = own.filter((s) => s.state === undefined);
        if (bad.length > 0) {
          failures.push(
            `empty state on a page whose source is ${bad.map((s) => `${s.source}=${String(s.state)}`).join(", ")}`,
          );
        } else if (unknown.length > 0) {
          failures.push(`empty state and no status for ${unknown.map((s) => s.source).join(", ")}`);
        } else if (!probe.sourceAware) {
          failures.push("empty state is not the source-aware one (PRP-139)");
        } else {
          // PRP-82 allows an empty state only for a source that is not connected or OPEN, so a
          // connected source with no data is written down as OPEN.
          const open = own.filter((s) => s.state === "connected_no_data").map((s) => s.source);
          if (open.length > 0) reasons.push(`OPEN: connected_no_data for ${open.join(", ")}`);
          reasons.push(
            `empty, source-aware: ${own.map((s) => `${s.source}=${String(s.state)}`).join(", ")}`,
          );
        }
      }
    } else if (allowed === undefined) {
      failures.push("empty state shown and no allowed reason is recorded");
    } else {
      reasons.push(`empty allowed (${allowed.owner}): ${allowed.reason}`);
    }
  } else if (expectation.rows !== undefined && probe.rows === 0) {
    // Rows expected, none seen and no empty marker: a wrong test id, or a blank or loading page.
    const noRows = allowed?.no_rows_reason?.trim() ?? "";
    if (allowed === undefined || noRows === "") {
      failures.push(`no ${expectation.rows} rows, no empty state and no no_rows_reason recorded`);
    } else {
      const bad = sources.filter((s) => states?.[s] === "connected" || states?.[s] === "failing");
      if (sources.length > 0 && states === undefined) {
        failures.push(`no ${expectation.rows} rows and the source status could not be read`);
      } else if (bad.length > 0) {
        failures.push(
          `no ${expectation.rows} rows and no empty state on a page whose source is ${bad.map((s) => `${s}=${String(states?.[s])}`).join(", ")}`,
        );
      } else {
        reasons.push(`no rows, no empty marker (${allowed.owner}): ${noRows}`);
      }
    }
  } else if (expectation.rows === undefined && probe.rows === 0 && allowed !== undefined) {
    reasons.push(`no data rows expected (${allowed.owner}): ${allowed.reason}`);
  }

  return enforceReason({
    route,
    status: failures.length === 0 ? "pass" : "fail",
    rows_seen: probe.rows,
    allowed_reason: reasons.length === 0 ? null : reasons.join("; "),
    ...(failures.length === 0 ? {} : { failures }),
  });
}

/** A pass with no row seen must carry a recorded reason; anything else is turned into a failure. */
export function enforceReason(result: WalkResult): WalkResult {
  if (result.status === "pass" && result.rows_seen === 0 && result.allowed_reason === null) {
    return {
      ...result,
      status: "fail",
      failures: ["pass with no rows seen and no allowed reason recorded"],
    };
  }
  return result;
}

/**
 * Folds the per-domain results of one route into one: any failing domain fails the route, and each
 * failure keeps its domain position (never the id). Pure.
 */
export function mergeDomainResults(route: string, perDomain: readonly WalkResult[]): WalkResult {
  if (perDomain.length === 0) {
    return {
      route,
      status: "fail",
      rows_seen: 0,
      allowed_reason: null,
      failures: ["page was not opened"],
    };
  }
  const failures = perDomain.flatMap((r, index) =>
    (r.failures ?? []).map((f) => `domain[${String(index)}]: ${f}`),
  );
  const rowsSeen = Math.max(...perDomain.map((r) => r.rows_seen));
  const best = [...perDomain]
    .reverse()
    .find((r) => r.status === "pass" && r.rows_seen === rowsSeen);
  const reason =
    best?.allowed_reason ??
    perDomain.find((r) => r.allowed_reason !== null)?.allowed_reason ??
    null;
  return enforceReason({
    route,
    status: failures.length === 0 ? "pass" : "fail",
    rows_seen: rowsSeen,
    allowed_reason: reason,
    ...(failures.length === 0 ? {} : { failures }),
  });
}

/** `?domain_id=` for the app's domain scope. */
export const withDomain = (route: string, domain: string): string =>
  `${route}${route.includes("?") ? "&" : "?"}domain_id=${encodeURIComponent(domain)}`;

export async function readableDomains(page: Page): Promise<string[]> {
  const answered = page.waitForResponse(
    (r) => r.url().includes("/api/v1/me/domains") && r.status() === 200,
    { timeout: 30_000 },
  );
  await page.goto("/");
  const body = (await (await answered).json()) as { items: { domain_id: string }[] };
  return body.items.map((item) => item.domain_id);
}

export type WalkLayout = "console" | "briefing" | "map";
export const WALK_LAYOUTS: readonly WalkLayout[] = ["console", "briefing", "map"];

/** Starts the page in `layoutId` (the choice a user makes in the account menu, stored per browser). */
export async function useLayoutForWalk(page: Page, layoutId: WalkLayout): Promise<void> {
  await page.addInitScript((id) => {
    window.localStorage.setItem(
      "ns.theme",
      JSON.stringify({ packId: "default", themeName: "light", layoutId: id }),
    );
  }, layoutId);
}

function pathsOf(hrefs: readonly string[]): string[] {
  return hrefs
    .filter((h) => h.startsWith("/"))
    .map((h) => h.split("?")[0] ?? h)
    .filter((h) => h !== "");
}

/**
 * The path of every link in the rendered primary navigation (no query string, no duplicates), in
 * the way each layout shows it: Briefing and Map open "All pages" (a dialog holding every group),
 * Console shows the page list of one area, so the walk chooses each rail area in turn.
 */
export async function navLinkPaths(page: Page, layoutId: WalkLayout): Promise<string[]> {
  const nav = page.getByRole("navigation", { name: "Primary" });
  if (layoutId === "console") {
    const areas = await nav
      .locator("button[data-rail-area]")
      .evaluateAll((els) => els.map((el) => el.getAttribute("data-rail-area") ?? ""));
    const all: string[] = [];
    for (const area of areas) {
      await nav
        .locator("button[data-rail-area]")
        .and(page.locator(`[data-rail-area="${area}"]`))
        .click();
      const hrefs = await nav
        .locator("[data-slot='console-page-list'] a[href]")
        .evaluateAll((els) => els.map((el) => el.getAttribute("href") ?? ""));
      all.push(...pathsOf(hrefs));
    }
    return [...new Set(all)];
  }
  const opener =
    layoutId === "map"
      ? nav.getByRole("button", { name: "Browse all pages" })
      : nav.getByRole("button", { name: /^(All pages|Menu)$/ });
  await opener.click();
  const dialog = page.getByRole("dialog", { name: /^(All pages|Menu)$/ });
  await dialog.waitFor({ timeout: 15_000 });
  // Every group must be open to list its links: a closed group renders none.
  const headers = dialog.locator("button[data-nav-group][aria-expanded='false']");
  for (let i = await headers.count(); i > 0; i -= 1) await headers.first().click();
  const hrefs = await dialog
    .locator("a[href]")
    .evaluateAll((els) => els.map((el) => el.getAttribute("href") ?? ""));
  await page.keyboard.press("Escape");
  return [...new Set(pathsOf(hrefs))];
}

/** Opens a detail route by following links from its list. Returns false when no link exists. */
export async function followVia(
  page: Page,
  list: string,
  link: string,
  then: string | undefined,
  domain: string,
): Promise<boolean> {
  await page.goto(withDomain(list, domain));
  await page.locator("main h1").first().waitFor({ timeout: 30_000 });
  await page.waitForLoadState("networkidle", { timeout: 20_000 }).catch(() => undefined);
  await page
    .locator(`${link}, [data-slot='empty-state'], [data-testid='error-state']`)
    .first()
    .waitFor({ timeout: 15_000 })
    .catch(() => undefined);
  const first = page.locator(link).first();
  if ((await first.count()) === 0) return false;
  if (then === undefined) {
    await first.click();
    return true;
  }
  const hrefs = await page
    .locator(link)
    .evaluateAll((els) => els.slice(0, 10).map((el) => el.getAttribute("href") ?? ""));
  for (const href of new Set(hrefs.filter((h) => h !== ""))) {
    await page.goto(href);
    await page.locator("main h1").first().waitFor({ timeout: 30_000 });
    await page.waitForLoadState("networkidle", { timeout: 20_000 }).catch(() => undefined);
    const next = page.locator(then).first();
    if ((await next.count()) > 0) {
      await next.click();
      return true;
    }
  }
  return false;
}

/** Matches the Python validator's `ENTRY_ASSET_RE` (scripts/gates/hosted_profile_evidence.py). */
export const ENTRY_ASSET_RE = /\/assets\/index-([A-Za-z0-9_-]+)\.js/;

/** The entry asset content hash from a served `index.html`, or null when none is referenced. */
export function extractEntryHash(html: string): string | null {
  return ENTRY_ASSET_RE.exec(html)?.[1] ?? null;
}

/** The `build.json` evidence record: names and hashes only. */
export interface BuildRecord {
  /** The deployed image tag the operator passed in `NS_HOSTED_IMAGE_TAG` (required). */
  readonly image_tag: string | null;
  /** The entry asset content hash the served site references. */
  readonly served_asset_hash: string | null;
  readonly config_keys: readonly string[];
}

const SAFE_VALUE = /^[A-Za-z0-9._-]{1,64}$/;

/** Reads the build the frontend serves (its entry asset hash) next to the deployed image tag. */
export async function readBuild(page: Page): Promise<BuildRecord> {
  const index = await page.request.get("/");
  const html = await index.text();
  const cfg = await page.request.get("/config.json");
  const config = cfg.ok() ? ((await cfg.json()) as Record<string, unknown>) : {};
  const tag = process.env["NS_HOSTED_IMAGE_TAG"];
  return {
    image_tag: tag !== undefined && SAFE_VALUE.test(tag) ? tag : null,
    served_asset_hash: extractEntryHash(html),
    config_keys: Object.keys(config).sort(),
  };
}

export interface CopilotRecord {
  readonly outcome: "answered" | "disabled" | "error" | "no_answer";
  /** Typed reason: the disabled reason code, or the turn status. Never answer text. */
  readonly reason: string | null;
  readonly answer_length: number;
  readonly citation_count: number;
}

export const CATALOG_QUESTION = "How many agents are in the catalog? Name the sources you used.";

/** Opens the assistant, asks one catalog question and records its shape (never its text). */
export async function askCopilot(page: Page, domain: string): Promise<CopilotRecord> {
  await page.goto(withDomain("/catalog", domain));
  await page.locator("main h1").first().waitFor({ timeout: 30_000 });
  await page.getByRole("button", { name: "Open assistant" }).click();
  await page.getByTestId("copilot-panel").waitFor({ timeout: 15_000 });
  const disabled = page.getByTestId("copilot-not-configured");
  const input = page.getByRole("textbox", { name: "Ask the assistant" });
  await disabled.or(input).first().waitFor({ timeout: 30_000 });
  if ((await disabled.count()) > 0) {
    const text = await disabled.innerText();
    const code = /Reason:\s*([A-Za-z0-9_.-]+)/.exec(text)?.[1] ?? null;
    return { outcome: "disabled", reason: code, answer_length: 0, citation_count: 0 };
  }
  await input.fill(CATALOG_QUESTION);
  await page.getByRole("button", { name: "Send" }).click();
  const turn = page.getByTestId("assistant-turn").first();
  await turn.waitFor({ timeout: 30_000 });
  const finished = page
    .getByTestId("answer-text")
    .or(page.getByTestId("turn-error"))
    .or(page.getByTestId("abstain"))
    .or(page.getByTestId("denied"))
    .first();
  await finished.waitFor({ timeout: 90_000 }).catch(() => undefined);
  const status = await turn.getAttribute("data-status");
  const answer = page.getByTestId("answer-text").first();
  const length = (await answer.count()) === 0 ? 0 : (await answer.innerText()).length;
  const citations = await page.getByTestId("citations").first().locator("li").count();
  if (length > 0) {
    return {
      outcome: "answered",
      reason: status,
      answer_length: length,
      citation_count: citations,
    };
  }
  const typed = (await page.getByTestId("turn-error").count()) > 0 ? "error" : "no_answer";
  return { outcome: typed, reason: status, answer_length: 0, citation_count: citations };
}
