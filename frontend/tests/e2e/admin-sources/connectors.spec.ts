import { expect, test } from "../../e2e-support/fixtures.ts";
import { actAsAdmin, axeViolations } from "./support.ts";

// PRP-57: create a connector configuration with a credential reference; a pasted value is blocked.

test.describe.configure({ mode: "serial" });

test("an admin creates a connector with a Key Vault reference", async ({ page }, testInfo) => {
  // Mock state outlives an attempt, so each attempt creates its own connector (issue 472).
  const connectorId = testInfo.retry === 0 ? "otel-e2e" : `otel-e2e-r${String(testInfo.retry)}`;
  await actAsAdmin(page);
  await page.goto("/admin/sources/connectors");
  await expect(page.getByTestId("connector-row").first()).toBeVisible();
  await expect(page.getByTestId("restart-note")).toContainText("Key Vault Secrets User");

  await page.getByRole("button", { name: "Create connector" }).click();
  const dialog = page.getByTestId("change-confirm-dialog");
  await dialog.getByLabel(/Connector id/).fill(connectorId);
  await dialog.getByLabel("Connector kind").selectOption("otel");
  await dialog.getByLabel(/Finance/).check();
  await dialog.getByLabel("Credential type").selectOption("key_vault_secret");

  await dialog.getByLabel(/Key Vault secret URI/).fill("hunter2-not-a-reference");
  await expect(dialog.getByText(/never accepted/)).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Confirm change" })).toBeDisabled();

  await dialog
    .getByLabel(/Key Vault secret URI/)
    .fill("https://kv-e2e.vault.azure.net/secrets/otel-token");
  await dialog.getByRole("button", { name: "Confirm change" }).click();

  await expect(page.getByTestId("change-done")).toBeVisible();
  await expect(page.getByTestId("connector-warnings")).toContainText("producer_not_in_store");
  await expect(page.getByTestId("connector-row").filter({ hasText: connectorId })).toBeVisible();
  expect(await axeViolations(page)).toEqual([]);
});

// PRP-142 item 11: while the status request is in flight the page shows a pending state, never
// the words "unavailable". The response is held with a per-test route (no shared mock state).
test("a delayed status response shows a skeleton and never 'unavailable'", async ({ page }) => {
  await actAsAdmin(page);
  let release: () => void = () => undefined;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/v1/admin/sources/status", async (route) => {
    await gate;
    await route.fallback();
  });
  await page.goto("/admin/sources/connectors");
  await expect(page.getByTestId("connector-row").first()).toBeVisible();
  await expect(page.getByTestId("status-loading")).toHaveCount(4);
  await expect(
    page
      .getByTestId("first-sources-panel")
      .locator('[data-slot="status-pill"][data-tone="pending"]'),
  ).toHaveCount(4);
  await expect(page.getByText(/unavailable/i)).toHaveCount(0);

  release();
  await expect(page.getByTestId("status-loading")).toHaveCount(0);
  await expect(page.getByText(/unavailable/i)).toHaveCount(0);
});
