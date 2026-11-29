import type { Page } from "@playwright/test";
import { expect, MOCK_API_URL, test } from "../../e2e-support/fixtures.ts";
import { mockPublicConfig } from "../../mock-api/server.ts";
import {
  EVIDENCE_AUDIT_REF,
  EVIDENCE_ENTITY_REF,
  EVIDENCE_INTERACTION_REF,
  EVIDENCE_RELATION_REF,
  GOVPOLICY_DOMAIN,
  GOVPOLICY_DOMAIN_ENGINE_OFF,
  GOVPOLICY_DOMAIN_FORBIDDEN,
  POLICY_DRAFT_READY_ID,
  POLICY_PII_ID,
  VIOLATION_OPEN_ID,
  VIOLATION_REFUSED_ID,
} from "../../mock-api/features/governance-policy.ts";

// PRP-106 item 6: the governance policy pages against the mock API (SYNTHETIC fixtures only). The
// stub session is the Viewer persona, which reads policy but holds neither govpolicy.manage nor
// action.propose, so the steward persona is applied to the policy API calls only (the mock reads
// the role from the fake token suffix and stands in for the API's permission checks). The tests
// share one mock API process and mutate its policy store, so they run serially in one worker.

test.describe.configure({ mode: "serial" });

const STEWARD_TOKEN = "ns-e2e-fake-token.Steward";
const q = (domain: string, extra = ""): string => `domain_id=${encodeURIComponent(domain)}${extra}`;

async function actAsSteward(page: Page): Promise<void> {
  await page.route("**/api/v1/governance/policy/**", (route) =>
    route.continue({
      headers: { ...route.request().headers(), authorization: `Bearer ${STEWARD_TOKEN}` },
    }),
  );
}

function trackContentRequests(page: Page): string[] {
  const hits: string[] = [];
  page.on("request", (request) => {
    if (/content-reads|\/content\b/.test(new URL(request.url()).pathname)) hits.push(request.url());
  });
  return hits;
}

test("the policies list shows the fixture policies and opens the published one", async ({
  page,
}) => {
  const content = trackContentRequests(page);
  await page.goto(`/governance/policies?${q(GOVPOLICY_DOMAIN)}`);
  await expect(page.getByTestId("policy-row").first()).toBeVisible();
  expect(await page.getByTestId("policy-row").count()).toBeGreaterThanOrEqual(3);
  await page.locator(`a[href*="policy_id=${POLICY_PII_ID}"]`).first().click();
  await expect(page).toHaveURL(/\/governance\/policy\?/);
  await expect(page.getByTestId("policy-facts")).toBeVisible();
  await expect(page.getByTestId("policy-status")).toBeVisible();
  expect(content).toEqual([]);
});

test("the published policy shows its bindings and a diff of its two versions", async ({ page }) => {
  await page.goto(`/governance/policy?${q(GOVPOLICY_DOMAIN, `&policy_id=${POLICY_PII_ID}`)}`);
  await expect(page.getByTestId("policy-facts")).toBeVisible();
  await expect(page.getByTestId("version-switcher")).toBeVisible();
  await expect(page.locator("[data-testid^='binding-row-']").first()).toBeVisible();
  await page.getByTestId("diff-from").selectOption("1");
  await page.getByTestId("diff-to").selectOption("2");
  const diff = page.getByTestId("version-diff");
  await expect(diff).toBeVisible();
  await expect(diff.getByTestId("diff-added")).toBeVisible();
  await expect(diff.getByTestId("diff-removed")).toBeVisible();
  await expect(diff.getByTestId("diff-changed")).toBeVisible();
});

test("a violation links each evidence reference to its page", async ({ page }) => {
  const content = trackContentRequests(page);
  const violation = `/governance/violation?${q(GOVPOLICY_DOMAIN, `&violation_id=${VIOLATION_OPEN_ID}`)}`;
  await page.goto(violation);
  await expect(page.getByTestId("violation-detail")).toBeVisible();
  const linkOf = (kind: string) =>
    page.locator(`[data-testid='evidence-item'][data-evidence-kind='${kind}'] a`).first();

  const entity = linkOf("catalog_entity");
  expect(await entity.getAttribute("href")).toContain("/catalog/entity");
  expect(await entity.getAttribute("href")).toContain(encodeURIComponent(EVIDENCE_ENTITY_REF));
  const relation = linkOf("relation");
  expect(await relation.getAttribute("href")).toContain("/catalog/edge");
  expect(await relation.getAttribute("href")).toContain(encodeURIComponent(EVIDENCE_RELATION_REF));
  const interaction = linkOf("interaction_record");
  const interactionHref = (await interaction.getAttribute("href")) ?? "";
  expect(interactionHref).toContain("/interactions?");
  expect(interactionHref).toContain(`interaction_id=${EVIDENCE_INTERACTION_REF}`);
  expect(await linkOf("audit_record").getAttribute("href")).toContain("/audit");
  await expect(
    page.locator("[data-evidence-kind='audit_record']").filter({ hasText: EVIDENCE_AUDIT_REF }),
  ).toBeVisible();

  await interaction.click();
  await expect(page).toHaveURL(/\/interactions\?.*interaction_id=int-synth-001/);
  await page.goto(violation);
  await linkOf("audit_record").click();
  await expect(page).toHaveURL(/\/audit\?/);
  await page.goto(violation);
  await linkOf("relation").click();
  await expect(page).toHaveURL(/\/catalog\/edge\?/);
  await page.goto(violation);
  await linkOf("catalog_entity").click();
  await expect(page).toHaveURL(/\/catalog\/entity\?/);
  expect(content).toEqual([]);
});

async function fillException(page: Page): Promise<void> {
  await page.getByTestId("request-exception-open").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByTestId("exception-reason").selectOption("migration_in_progress");
  await dialog
    .getByTestId("exception-justification")
    .fill("Synthetic justification: migration finishes next sprint.");
  const expiry = new Date(Date.now() + 30 * 86_400_000).toISOString().slice(0, 10);
  await dialog.getByTestId("exception-expiry").fill(expiry);
  await dialog.getByTestId("exception-submit").click();
}

test("a persona that may propose requests an exception and gets the review item link", async ({
  page,
}) => {
  await actAsSteward(page);
  await page.goto(
    `/governance/violation?${q(GOVPOLICY_DOMAIN, `&violation_id=${VIOLATION_OPEN_ID}`)}`,
  );
  await fillException(page);
  const requested = page.getByTestId("exception-requested");
  await expect(requested).toBeVisible();
  const link = requested.getByRole("link", { name: "Open the review item" });
  expect(await link.getAttribute("href")).toContain("/review/item");
  expect(await link.getAttribute("href")).toContain("item_id=review-exc-");
});

test("a refused exception request shows the server message", async ({ page }) => {
  await actAsSteward(page);
  await page.goto(
    `/governance/violation?${q(GOVPOLICY_DOMAIN, `&violation_id=${VIOLATION_REFUSED_ID}`)}`,
  );
  await fillException(page);
  const refused = page.getByTestId("exception-refused");
  await expect(refused).toBeVisible();
  await expect(refused).toContainText("The violation is no longer open.");
  await expect(page.getByTestId("exception-requested")).toHaveCount(0);
});

test("a viewer cannot request an exception and is told so", async ({ page }) => {
  await page.goto(
    `/governance/violation?${q(GOVPOLICY_DOMAIN, `&violation_id=${VIOLATION_OPEN_ID}`)}`,
  );
  await fillException(page);
  await expect(page.getByTestId("exception-refused")).toBeVisible();
});

test("the exceptions list shows the fixture exceptions", async ({ page }) => {
  await page.goto(`/governance/exceptions?${q(GOVPOLICY_DOMAIN)}`);
  await expect(page.getByTestId("exception-row").first()).toBeVisible();
});

test("a domain the viewer may not read shows the forbidden state", async ({ page }) => {
  await page.goto(`/governance/policies?${q(GOVPOLICY_DOMAIN_FORBIDDEN)}`);
  await expect(page.getByTestId("forbidden-state")).toBeVisible();
  await page.goto(`/governance/violations?${q(GOVPOLICY_DOMAIN_FORBIDDEN)}`);
  await expect(page.getByTestId("forbidden-state")).toBeVisible();
});

test("a domain whose policy engine is off shows the engine-off state", async ({ page }) => {
  await page.goto(`/governance/policies?${q(GOVPOLICY_DOMAIN_ENGINE_OFF)}`);
  await expect(page.getByTestId("engine-off")).toBeVisible();
});

test("saving the ready draft succeeds, and a second stale save asks for a reload", async ({
  page: first,
  context,
}) => {
  const second = await context.newPage();
  await second.route("**/config.json", (route) =>
    route.fulfill({ json: mockPublicConfig(MOCK_API_URL) }),
  );
  const url = `/governance/policy/edit?${q(GOVPOLICY_DOMAIN, `&policy_id=${POLICY_DRAFT_READY_ID}`)}`;
  try {
    for (const page of [first, second]) {
      await actAsSteward(page);
      await page.goto(url);
      await expect(page.getByTestId("rule-card").first()).toBeVisible();
    }
    await first.getByLabel("Name").first().fill("Owner policy, edited by e2e");
    await first.getByRole("button", { name: "Save draft" }).click();
    await expect(first.getByTestId("save-notice")).toBeVisible();

    await second.getByLabel("Name").first().fill("Owner policy, edited elsewhere");
    await second.getByRole("button", { name: "Save draft" }).click();
    const stale = second.getByTestId("save-stale");
    await expect(stale).toBeVisible();
    await expect(stale).toContainText("changed by someone else");
    await expect(stale.getByRole("button", { name: "Reload" })).toBeVisible();
  } finally {
    await second.close();
  }
});

test("publishing the ready draft records an intent and the status stays draft", async ({
  page,
}) => {
  await actAsSteward(page);
  await page.goto(
    `/governance/policy?${q(GOVPOLICY_DOMAIN, `&policy_id=${POLICY_DRAFT_READY_ID}`)}`,
  );
  await expect(page.getByTestId("policy-status")).toContainText(/draft/i);
  await page.getByRole("button", { name: "Publish", exact: true }).click();
  const result = page.getByTestId("stage-result");
  await expect(result).toBeVisible();
  await expect(result.getByTestId("intent-state")).not.toBeEmpty();
  await expect(result.getByTestId("intent-kind")).not.toBeEmpty();
  expect(
    await result.getByRole("link", { name: "Open the action" }).getAttribute("href"),
  ).toContain("/actions/detail");
  await expect(page.getByTestId("policy-status")).toContainText(/draft/i);
});
