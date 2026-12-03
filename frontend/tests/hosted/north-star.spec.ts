import AxeBuilder from "@axe-core/playwright";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { WCAG_TAGS } from "../helpers/axe.ts";

/**
 * PRP-109 item 6, MANUAL operator-attended gate (see playwright.hosted.config.ts): the hosted
 * north-star scenario S1-S10 in the dedicated `north-star-acceptance` domain.
 *
 * It never signs in and never stores a token. It replays three browser sessions that the operator
 * saved after signing in by hand (steward A = maker, steward B = checker, auditor). A bearer token
 * the app itself sends is held in memory only, to read ids and to propose the two capture policy
 * changes (no UI proposes those yet); it is never written to a file, a log or the evidence.
 *
 * Inputs (all required; a missing one FAILS the run with the fix, it is never skipped):
 *   NS_HOSTED_URL                         base URL of the deployed frontend (config)
 *   NS_NORTH_STAR_CUSTOMER_ID             the deployment's own customer id (never synthco)
 *   NS_NORTH_STAR_EVIDENCE_DIR            evidence directory, docs/evidence/north-star/<date>-<tag>
 *   temp/hosted-demo/north-star-steward-a.json   storageState of steward A (maker)
 *   temp/hosted-demo/north-star-steward-b.json   storageState of steward B (checker)
 *   temp/hosted-demo/north-star-auditor.json     storageState of the auditor (audit.read)
 * Optional: NS_NORTH_STAR_CLOUD (commercial|government, default commercial),
 *   NS_NORTH_STAR_WEBHOOK_CONFIGURED=1 (the operator stored a webhook; otherwise S6 is OPEN),
 *   NS_NORTH_STAR_WAIT_MS (wait for the violation after capture, default 300000), and one
 *   `<state>.session.json` MSAL sessionStorage dump per state file, replayed into each page.
 * The default hosted config still needs temp/hosted-demo/auth.json for its global setup: copy
 * any one of the three state files there (this spec does not use it).
 *
 * Output (in the evidence directory): steps.json, trail.json, deliveries.json. No content, no
 * tokens, no PII beyond pseudonyms. The operator adds readiness.json, playwright.md, README.md and
 * validates with scripts/gates/north_star_evidence.py.
 */

type StepName =
  | "registered"
  | "approved"
  | "captured"
  | "classified"
  | "violation_opened"
  | "notified"
  | "fix_proposed"
  | "fix_approved"
  | "fix_verified"
  | "violation_resolved";
const STEP_ORDER: readonly StepName[] = [
  "registered",
  "approved",
  "captured",
  "classified",
  "violation_opened",
  "notified",
  "fix_proposed",
  "fix_approved",
  "fix_verified",
  "violation_resolved",
];
type StepStatus = "present" | "missing" | "failed" | "open";
interface StepRecord {
  step: StepName;
  status: StepStatus;
  at: string | null;
  ids: string[];
  reason: string | null;
}
interface TrailStepWire {
  step: StepName;
  status: "present" | "missing" | "failed";
  at: string | null;
  audit_ids: string[];
  refs: string[];
}
interface TrailWire {
  steps: TrailStepWire[];
  complete: boolean;
  chain_verified: boolean;
  [key: string]: unknown;
}

const STATE_DIR = fileURLToPath(new URL("../../../temp/hosted-demo/", import.meta.url));
const ACTORS = {
  a: "north-star-steward-a.json",
  b: "north-star-steward-b.json",
  auditor: "north-star-auditor.json",
} as const;
type ActorName = keyof typeof ACTORS;
const DOMAIN_SLUG = "north-star-acceptance";
const VERSION_SLUG = "north-star-test-agent-v1";
const CAPTURE_POLICY_SLUG = "north-star-capture";
const CAPTURE_POLICY_FILE = fileURLToPath(
  new URL("../../../temp/north-star/capture-policy.proposed.json", import.meta.url),
);
const REASON = "north_star_acceptance";
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

function stateFile(actor: ActorName): string {
  return `${STATE_DIR}${ACTORS[actor]}`;
}

/** Fails fast, naming the missing input and how to create it. Never skips. */
function refuseUnlessReady(): { customer: string; cloud: string; evidenceDir: string } {
  const problems: string[] = [];
  for (const actor of Object.keys(ACTORS) as ActorName[]) {
    if (!existsSync(stateFile(actor))) {
      problems.push(
        `temp/hosted-demo/${ACTORS[actor]} is missing: sign in by hand as ${actor === "auditor" ? "the auditor" : `steward ${actor.toUpperCase()}`} and save a Playwright storageState there (docs/evidence/north-star/README.md)`,
      );
    }
  }
  const customer = process.env["NS_NORTH_STAR_CUSTOMER_ID"] ?? "";
  if (customer === "" || customer === "synthco") {
    problems.push(
      "NS_NORTH_STAR_CUSTOMER_ID must be the deployment's own customer id (never synthco)",
    );
  }
  const evidenceDir = process.env["NS_NORTH_STAR_EVIDENCE_DIR"] ?? "";
  if (evidenceDir === "") {
    problems.push(
      "NS_NORTH_STAR_EVIDENCE_DIR is not set: docs/evidence/north-star/<yyyy-mm-dd>-<image-tag>",
    );
  }
  const cloud = process.env["NS_NORTH_STAR_CLOUD"] ?? "commercial";
  if (cloud !== "commercial" && cloud !== "government") {
    problems.push("NS_NORTH_STAR_CLOUD must be commercial or government");
  }
  if (problems.length > 0) {
    throw new Error(`north-star run refused:\n- ${problems.join("\n- ")}`);
  }
  return { customer, cloud, evidenceDir };
}

/** Keeps evidence free of hosts and long text: no URLs, one line, bounded. */
function safeReason(text: string): string {
  const line = text.split("\n")[0] ?? "";
  return line.replace(/\b[a-z][a-z0-9+.-]{1,12}:\/\/\S+/gi, "<url>").slice(0, 200);
}

async function axeIgnoringTabster(page: Page): Promise<unknown[]> {
  const results = await new AxeBuilder({ page })
    .withTags([...WCAG_TAGS])
    .exclude("[data-tabster-dummy]")
    .analyze();
  return results.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length }));
}

interface Actor {
  readonly name: ActorName;
  readonly context: BrowserContext;
  readonly page: Page;
  /** In-memory bearer the app itself sent; never persisted or logged. */
  readonly bearer: () => string;
}

/** A signed-in actor: replays the saved session; the app's own bearer is kept in memory only. */
async function openActor(browser: Browser, name: ActorName, baseURL: string): Promise<Actor> {
  const context = await browser.newContext({ baseURL, storageState: stateFile(name) });
  const sessionFile = stateFile(name).replace(/\.json$/, ".session.json");
  if (existsSync(sessionFile)) {
    const entries = JSON.parse(readFileSync(sessionFile, "utf8")) as Record<string, string>;
    await context.addInitScript((saved: Record<string, string>) => {
      for (const [key, value] of Object.entries(saved)) {
        if (window.sessionStorage.getItem(key) === null) window.sessionStorage.setItem(key, value);
      }
    }, entries);
  }
  const page = await context.newPage();
  let bearer = "";
  page.on("request", (request) => {
    const header = request.headers()["authorization"];
    if (header !== undefined && request.url().includes("/api/v1/")) bearer = header;
  });
  const seen = page.waitForResponse((r) => r.url().includes("/api/v1/me/domains"));
  await page.goto("/");
  await seen;
  expect(bearer, `${name}: the app sent no bearer; the saved session has expired`).not.toBe("");
  return { name, context, page, bearer: () => bearer };
}

type Json = Record<string, unknown>;

function authHeader(actor: Actor): Record<string, string> {
  return { authorization: actor.bearer() };
}

async function getJson<T>(actor: Actor, path: string): Promise<T> {
  const response = await actor.context.request.get(path, { headers: authHeader(actor) });
  expect(
    response.ok(),
    `${actor.name}: GET ${path.split("?")[0] ?? ""} gave ${response.status()}`,
  ).toBe(true);
  return (await response.json()) as T;
}

async function postJson<T>(actor: Actor, path: string, body?: unknown): Promise<T> {
  const response = await actor.context.request.post(path, {
    headers: authHeader(actor),
    ...(body === undefined ? {} : { data: body }),
  });
  expect(
    response.ok(),
    `${actor.name}: POST ${path.split("?")[0] ?? ""} gave ${response.status()}`,
  ).toBe(true);
  return (await response.json()) as T;
}

interface IntentView {
  intent: {
    intent_id: string;
    action_kind: string;
    state: string;
    target: { canonical_id: string };
    confirmation_hash: string | null;
  };
}

/** Waits for an intent to reach a terminal state; anything but `succeeded` is a failure. */
async function awaitIntentSucceeded(actor: Actor, domain: string, intentId: string): Promise<void> {
  const path = `/api/v1/actions/domains/${encodeURIComponent(domain)}/intents/${encodeURIComponent(intentId)}`;
  await expect
    .poll(async () => (await getJson<IntentView>(actor, path)).intent.state, {
      timeout: 120_000,
      intervals: [2_000, 5_000],
    })
    .toMatch(/^(succeeded|failed|rolled_back|expired)$/);
  const final = (await getJson<IntentView>(actor, path)).intent.state;
  expect(final, "the intent ended in a state other than succeeded").toBe("succeeded");
}

/** The pending maker-checker review item that carries this intent (checker's view). */
async function findReviewItem(checker: Actor, domain: string, intentId: string): Promise<string> {
  let found = "";
  await expect
    .poll(
      async () => {
        const list = await getJson<{ items: { item_id: string; intent_id: string | null }[] }>(
          checker,
          `/api/v1/review/domains/${encodeURIComponent(domain)}/items?kind=maker_checker&limit=100`,
        );
        found = list.items.find((i) => i.intent_id === intentId)?.item_id ?? "";
        return found;
      },
      { timeout: 60_000, intervals: [2_000, 5_000] },
    )
    .not.toBe("");
  return found;
}

/** Steward B approves the item through the review page (claim first when offered). */
async function approveInUi(checker: Actor, domain: string, itemId: string): Promise<void> {
  await checker.page.goto(
    `/review/item?item_id=${encodeURIComponent(itemId)}&domain_id=${encodeURIComponent(domain)}`,
  );
  await expect(checker.page.getByTestId("review-item")).toBeVisible();
  const claim = checker.page.getByRole("button", { name: "Claim this item" });
  if ((await claim.count()) > 0) await claim.click();
  await checker.page.getByRole("textbox", { name: "Reason for your decision" }).fill(REASON);
  await expect(checker.page.getByRole("button", { name: "Approve" })).toBeEnabled();
  await checker.page.getByRole("button", { name: "Approve" }).click();
}

/** The newest intent of a kind on a target that is not yet terminal (maker's view). */
async function newestOpenIntent(
  maker: Actor,
  domain: string,
  kind: string,
  targetId: string,
): Promise<string> {
  let found = "";
  await expect
    .poll(
      async () => {
        const list = await getJson<{ items: IntentView[] }>(
          maker,
          `/api/v1/actions/domains/${encodeURIComponent(domain)}/intents?limit=50`,
        );
        found =
          list.items.find(
            (v) =>
              v.intent.action_kind === kind &&
              v.intent.target.canonical_id === targetId &&
              ["awaiting_approval", "executing", "succeeded"].includes(v.intent.state),
          )?.intent.intent_id ?? "";
        return found;
      },
      { timeout: 60_000, intervals: [2_000, 5_000] },
    )
    .not.toBe("");
  return found;
}

test.describe.configure({ mode: "serial" });

test("north-star: the governance chain S1-S10 through the hosted UI", async ({ browser }) => {
  test.setTimeout(30 * 60_000);
  const { customer, cloud, evidenceDir } = refuseUnlessReady();
  const baseURL = process.env["NS_HOSTED_URL"] ?? "";
  expect(baseURL, "NS_HOSTED_URL is not set").not.toBe("");

  const id = (type: string, slug: string): string =>
    `${cloud}:${customer}:neurosphere:${type}:${slug}`;
  const domain = id("domain", DOMAIN_SLUG);
  const versionId = id("agent_version", VERSION_SLUG);
  const capturePolicyTarget = id("capture_policy", CAPTURE_POLICY_SLUG);

  const records = new Map<StepName, StepRecord>();
  for (const step of STEP_ORDER) {
    records.set(step, { step, status: "open", at: null, ids: [], reason: "not reached" });
  }
  const mark = (step: StepName, status: StepStatus, ids: string[], reason: string | null): void => {
    records.set(step, {
      step,
      status,
      at: status === "present" ? new Date().toISOString() : null,
      ids: ids.slice(0, 8),
      reason: status === "present" ? null : (reason ?? "no reason recorded"),
    });
  };
  let trail: TrailWire | null = null;
  let deliveries: Json[] = [];
  const webhookConfigured = process.env["NS_NORTH_STAR_WEBHOOK_CONFIGURED"] === "1";

  const write = (): void => {
    mkdirSync(evidenceDir, { recursive: true });
    const steps = STEP_ORDER.map((s) => records.get(s) as StepRecord);
    const complete = steps.every((s) => s.status === "present");
    const tag = evidenceDir.replace(/\\/g, "/").split("/").pop() ?? "";
    writeFileSync(
      `${evidenceDir}/steps.json`,
      `${JSON.stringify(
        {
          image_tag: tag.replace(/^\d{4}-\d{2}-\d{2}-/, ""),
          complete,
          chain_verified: trail?.chain_verified ?? false,
          steps,
        },
        null,
        2,
      )}\n`,
    );
    if (trail !== null) {
      writeFileSync(`${evidenceDir}/trail.json`, `${JSON.stringify(trail, null, 2)}\n`);
    }
    writeFileSync(
      `${evidenceDir}/deliveries.json`,
      `${JSON.stringify({ webhook_configured: webhookConfigured, deliveries }, null, 2)}\n`,
    );
  };

  /** Runs one step; on failure records it, marks the rest not reached, writes evidence, rethrows. */
  const run = async (steps: StepName[], body: () => Promise<string[]>): Promise<void> => {
    try {
      const ids = await body();
      for (const s of steps) mark(s, "present", ids, null);
    } catch (error) {
      const reason = safeReason(error instanceof Error ? error.message : String(error));
      for (const s of steps) mark(s, "failed", [], reason);
      write();
      throw error;
    }
  };

  const [a, b, auditor] = await Promise.all(
    (Object.keys(ACTORS) as ActorName[]).map((n) => openActor(browser, n, baseURL)),
  ).then((list) => list as [Actor, Actor, Actor]);

  try {
    // S1: the agent version exists in the dedicated domain (seeded as a draft through the APIs).
    await run(["registered"], async () => {
      await a.page.goto(
        `/catalog/entity?entity_id=${encodeURIComponent(versionId)}&domain_id=${encodeURIComponent(domain)}`,
      );
      await expect(a.page.getByTestId("agent-approval-panel")).toBeVisible();
      return [versionId];
    });

    // S2: approved through agent_version_approve by a second steward (A submits, B approves).
    await run(["approved"], async () => {
      const approvalPath = `/api/v1/catalog/approvals/domains/${encodeURIComponent(domain)}/agent-versions/${encodeURIComponent(versionId)}`;
      const status = await getJson<{ approval: { state?: string } }>(a, approvalPath);
      if (status.approval.state === "approved") return [versionId];
      await a.page.getByRole("button", { name: "Submit for approval" }).click();
      await a.page.getByRole("button", { name: "Confirm change" }).click();
      const intentId = await newestOpenIntent(a, domain, "agent_version_approve", versionId);
      await approveInUi(b, domain, await findReviewItem(b, domain, intentId));
      await awaitIntentSucceeded(a, domain, intentId);
      await a.page.reload();
      await expect(a.page.getByText("Stored approval:")).toBeVisible();
      return [intentId];
    });

    // S3 (enable): capture is turned on only by approved capture_policy_change actions, proposed
    // by A and approved by B, in the dedicated domain. Skipped when the policy is already active.
    await run(["captured"], async () => {
      const list = await getJson<{
        items: { policy_id: string; state: string; version: number }[];
      }>(
        a,
        `/api/v1/admin/interactions/capture-policies?domain_id=${encodeURIComponent(domain)}&limit=50`,
      );
      const current = list.items.find((p) => p.policy_id === CAPTURE_POLICY_SLUG);
      const intents: string[] = [];
      const change = async (version: number, state: string, policy: unknown): Promise<void> => {
        const operations: unknown[] = [
          { op: "test", path: "/version", value: version },
          { op: "replace", path: "/state", value: state },
        ];
        if (policy !== undefined)
          operations.push({ op: "replace", path: "/policy", value: policy });
        const base = `/api/v1/actions/domains/${encodeURIComponent(domain)}/intents`;
        const drafted = await postJson<IntentView>(a, base, {
          action_kind: "capture_policy_change",
          target: { canonical_id: capturePolicyTarget, entity_type: "capture_policy" },
          target_version: `v${version}`,
          proposed_diff: { format: "json_patch", operations },
          evidence: [],
          idempotency_key: `north-star-${state}-${Date.now()}-${crypto.randomUUID()}`,
          channel: "rest",
          dry_run: false,
        });
        const intentId = drafted.intent.intent_id;
        await postJson(a, `${base}/${intentId}/validate`);
        const presented = await postJson<IntentView>(a, `${base}/${intentId}/confirmation`);
        await postJson(a, `${base}/${intentId}/confirm`, {
          confirmation_hash: presented.intent.confirmation_hash,
        });
        await approveInUi(b, domain, await findReviewItem(b, domain, intentId));
        await awaitIntentSucceeded(a, domain, intentId);
        intents.push(intentId);
      };
      if (current === undefined) {
        expect(
          existsSync(CAPTURE_POLICY_FILE),
          "temp/north-star/capture-policy.proposed.json is missing: run north_star_seed.py first",
        ).toBe(true);
        const policy = JSON.parse(readFileSync(CAPTURE_POLICY_FILE, "utf8")) as unknown;
        await change(0, "proposed", policy);
        await change(1, "active", undefined);
      } else if (current.state === "proposed") {
        await change(current.version, "active", undefined);
      } else {
        expect(current.state, "the capture policy is not usable").toBe("active");
      }
      return intents.length > 0 ? intents : [capturePolicyTarget];
    });
    // The operator stores the interaction_capture setting and sends the synthetic prompts (the
    // README lists both); S3-S6 are then read from the trail, never claimed by this spec.
    mark("captured", "open", [], "awaiting trail evidence");

    // Wait for the violation the policy engine opens from the synthetic prompts.
    const waitMs = Number(process.env["NS_NORTH_STAR_WAIT_MS"] ?? "300000");
    let violationId = "";
    await expect
      .poll(
        async () => {
          const list = await getJson<{
            items: { violation: { violation_id: string; status: string } }[];
          }>(
            a,
            `/api/v1/governance/policy/domains/${encodeURIComponent(domain)}/violations?status=open&limit=20`,
          );
          violationId = list.items[0]?.violation.violation_id ?? "";
          return violationId;
        },
        { timeout: waitMs, intervals: [5_000, 10_000] },
      )
      .toMatch(UUID_RE);
    const violationCanonical = id("policy_violation", violationId);

    // S7: the owner drafts agent_version_suspend naming the violation as evidence.
    let suspendIntent = "";
    await run(["fix_proposed"], async () => {
      await a.page.goto(
        `/governance/violation?domain_id=${encodeURIComponent(domain)}&violation_id=${encodeURIComponent(violationId)}`,
      );
      await expect(a.page.getByTestId("related-links")).toBeVisible();
      await a.page.goto(
        `/catalog/entity?entity_id=${encodeURIComponent(versionId)}&domain_id=${encodeURIComponent(domain)}`,
      );
      await a.page.getByLabel("Suspension reason code").fill(REASON);
      await a.page.getByLabel("Suspension evidence ID").fill(violationCanonical);
      await a.page.getByRole("button", { name: "Suspend agent version" }).click();
      await a.page.getByRole("button", { name: "Confirm change" }).click();
      suspendIntent = await newestOpenIntent(a, domain, "agent_version_suspend", versionId);
      return [suspendIntent];
    });

    // S8: a second steward approves it.
    await run(["fix_approved"], async () => {
      await approveInUi(b, domain, await findReviewItem(b, domain, suspendIntent));
      return [suspendIntent];
    });

    // S9: the executor applies and verifies it (verified read-back: approval suspended).
    await run(["fix_verified"], async () => {
      await awaitIntentSucceeded(a, domain, suspendIntent);
      const status = await getJson<{ approval: { state?: string } }>(
        a,
        `/api/v1/catalog/approvals/domains/${encodeURIComponent(domain)}/agent-versions/${encodeURIComponent(versionId)}`,
      );
      expect(status.approval.state, "read-back approval state").toBe("suspended");
      return [suspendIntent];
    });

    // S10: the violation is resolved with that intent id.
    await run(["violation_resolved"], async () => {
      const path = `/api/v1/governance/policy/domains/${encodeURIComponent(domain)}/violations/${encodeURIComponent(violationId)}`;
      await expect
        .poll(
          async () => (await getJson<{ violation: { status: string } }>(a, path)).violation.status,
          { timeout: 120_000, intervals: [2_000, 5_000] },
        )
        .toBe("resolved");
      const view = await getJson<{
        violation: { resolution?: { intent_id?: string | null } | null };
      }>(a, path);
      expect(view.violation.resolution?.intent_id, "resolution names the fix intent").toBe(
        suspendIntent,
      );
      return [violationId, suspendIntent];
    });

    // The auditor reads the trail through the UI and the API. The trail is the source of truth for
    // the steps this spec does not drive: S3 captured, S4 classified, S5 opened, S6 notified.
    await auditor.page.goto(`/governance/trail?violation_id=${encodeURIComponent(violationId)}`);
    await expect(auditor.page.getByTestId("trail-steps")).toBeVisible();
    await expect(auditor.page.getByTestId("trail-step")).toHaveCount(10);
    expect(await axeIgnoringTabster(auditor.page)).toEqual([]);
    trail = await getJson<TrailWire>(
      auditor,
      `/api/v1/governance/trail?violation_id=${encodeURIComponent(violationId)}`,
    );
    for (const row of trail.steps) {
      const driven = [
        "registered",
        "approved",
        "fix_proposed",
        "fix_approved",
        "fix_verified",
        "violation_resolved",
      ];
      const refs = [...row.refs, ...row.audit_ids];
      if (driven.includes(row.step)) {
        if (row.status !== "present") {
          mark(row.step, "failed", [], `the trail reports this step ${row.status}`);
        } else if (records.get(row.step)?.status === "present") {
          mark(
            row.step,
            "present",
            refs.length > 0 ? refs : (records.get(row.step)?.ids ?? []),
            null,
          );
        }
        continue;
      }
      if (row.status === "present") {
        mark(row.step, "present", refs, null);
      } else if (row.step === "notified" && !webhookConfigured) {
        mark(
          row.step,
          "open",
          [],
          "no operator webhook is configured; delivery status recorded as is",
        );
      } else {
        mark(
          row.step,
          row.status === "failed" ? "failed" : "open",
          [],
          `the trail reports this step ${row.status}`,
        );
      }
    }

    // Real delivery status for the steward subscription (metadata only, whitelisted fields).
    const rows = await auditor.context.request.get(
      "/api/v1/admin/notifications/deliveries?limit=50",
      { headers: authHeader(auditor) },
    );
    if (rows.ok()) {
      const body = (await rows.json()) as { items: Json[] };
      deliveries = body.items.map((d) => ({
        delivery_id: d["delivery_id"],
        status: d["status"],
        attempts: d["attempts"],
        channel_id: d["channel_id"],
      }));
    }
  } finally {
    write();
    await Promise.all([a.context.close(), b.context.close(), auditor.context.close()]);
  }
});
