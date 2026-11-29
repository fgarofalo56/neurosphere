import { expect, test } from "../e2e-support/fixtures.ts";
import { APPROVAL_DOMAIN, APPROVAL_ENTITY } from "../mock-api/features/catalog-approval.ts";
import { analyze, blocking, openSample } from "./a11y/axe-support.ts";

const sample = {
  pattern: "/catalog/entity",
  name: "agent approval",
  url: `/catalog/entity?domain_id=${encodeURIComponent(APPROVAL_DOMAIN)}&entity_id=${encodeURIComponent(APPROVAL_ENTITY)}`,
  ready: "[data-testid='agent-approval-panel'] table",
  persona: "Steward",
};

test("agent version shows rule results and confirms the exact internal change", async ({
  page,
}) => {
  await openSample(page, sample);
  const panel = page.getByTestId("agent-approval-panel");
  await expect(panel).toContainText("registration_required_approval");
  await expect(panel).toContainText("audit");
  await panel.getByRole("button", { name: "Submit for approval" }).focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toContainText("NeuroSphere state change");
  await expect(dialog.getByTestId("change-target")).toHaveText(APPROVAL_ENTITY);
  await expect(dialog.getByTestId("change-version")).toHaveText("etag-approval-1");
  await expect(dialog.getByTestId("approval-exact-diff")).toContainText(
    '"path": "/approval/policy_version"',
  );
  expect(blocking((await analyze(page)).violations)).toEqual([]);
  await dialog.getByRole("button", { name: "Confirm change" }).click();
  await expect(panel.getByRole("status").filter({ hasText: "Intent status" })).toContainText(
    "awaiting_approval",
  );
  await expect(panel).toContainText("Stored approval: not_required");
  await expect(panel.getByRole("link", { name: "Open the review item" })).toBeVisible();
});

test("suspension carries only evidence IDs and cancellation restores keyboard focus", async ({
  page,
}) => {
  await openSample(page, sample);
  const evidence = "commercial:e2e:neurosphere:policy_violation:approval-evidence";
  await page.getByLabel("Suspension evidence ID").fill(evidence);
  const request = page.waitForRequest((r) => r.url().endsWith("/suspend") && r.method() === "POST");
  const trigger = page.getByRole("button", { name: "Suspend agent version" });
  await trigger.click();
  expect((await request).postDataJSON()).toMatchObject({
    channel: "button",
    reason_code: "policy_violation",
    evidence: [evidence],
  });
  const dialog = page.getByRole("alertdialog");
  await expect(dialog.getByTestId("approval-exact-diff")).toContainText('"suspended"');
  const patch = JSON.parse(await dialog.getByTestId("approval-exact-diff").innerText()) as {
    operations: { op: string; path: string }[];
  };
  expect(patch.operations.filter((op) => op.path === "/lifecycle_status")).toEqual([
    { op: "test", path: "/lifecycle_status", value: "draft" },
  ]);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("group", { name: "Approval workflow" })).toBeFocused();
});

test("viewer sees read-only approval state and ordinary agents have no panel", async ({ page }) => {
  // The shared mock domain inventory grants action.propose regardless of token persona.
  // Override only that inventory response to exercise the actual read-only permission state.
  await page.route("**/api/v1/me/domains", async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as { items: { permissions: string[] }[] };
    for (const item of body.items) item.permissions = ["data.read"];
    await route.fulfill({ response, json: body });
  });
  await page.goto(sample.url);
  await expect(page.getByTestId("agent-approval-panel")).toContainText("Read only: action.propose");
  await expect(page.getByRole("button", { name: "Submit for approval" })).toHaveCount(0);
  await page.goto(
    `/catalog/entity?domain_id=${encodeURIComponent(APPROVAL_DOMAIN)}&entity_id=${encodeURIComponent("commercial:e2e:catalog:agent:sample-agent")}`,
  );
  await expect(page.getByTestId("entity-id")).toBeVisible();
  await expect(page.getByTestId("agent-approval-panel")).toHaveCount(0);
});
