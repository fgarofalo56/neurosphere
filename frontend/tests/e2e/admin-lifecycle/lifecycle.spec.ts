import { expect, test } from "../../e2e-support/fixtures.ts";
import { actAs, axeViolations } from "../admin-core/support.ts";

// PRP-83 item 6: holds, data-subject requests and the residency card against the mock API
// (synthetic data only; the mock stands in for the API's permission checks).

test("an admin sees the dry run banner, the holds, the requests and the residency card", async ({
  page,
}) => {
  await actAs(page, "Admin");
  await page.goto("/admin/lifecycle");
  await expect(page.getByTestId("mode-banner")).toContainText("nothing is deleted");
  await expect(page.getByTestId("hold-row").first()).toBeVisible();
  await expect(page.getByTestId("request-row").first()).toContainText("blocked by a legal hold");
  await expect(page.getByTestId("residency-row")).toHaveCount(2);
  await expect(page.getByTestId("residency-policy")).toContainText("approved region");
  expect(await axeViolations(page)).toEqual([]);
});

test("a hold is placed with its exact selectors, read back, then released after a second confirmation", async ({
  page,
}) => {
  await actAs(page, "Admin");
  await page.goto("/admin/lifecycle");
  await page.getByRole("button", { name: "Place hold" }).click();
  const dialog = page.getByTestId("change-confirm-dialog");
  await dialog.getByLabel(/Reason code/).fill("litigation");
  await expect(dialog.getByRole("button", { name: "Confirm change" })).toBeDisabled();
  await dialog.getByLabel("Data class").fill("interaction_content");
  await expect(dialog.getByTestId("change-diff")).toContainText("interaction_content");
  await expect(dialog.getByTestId("change-diff")).toContainText(
    "Blocks deletion and expiry of matching records",
  );
  await dialog.getByRole("button", { name: "Confirm change" }).click();
  await expect(page.getByTestId("holds-done")).toContainText("read back");
  const row = page.getByTestId("hold-row").filter({ hasText: "interaction_content" });
  await expect(row).toHaveCount(1);

  await row.getByRole("button", { name: /^Release / }).click();
  const release = page.getByTestId("change-confirm-dialog");
  await expect(release.getByRole("button", { name: "Confirm change" })).toBeDisabled();
  await release.getByLabel(/Type RELEASE/).fill("RELEASE");
  await release.getByRole("button", { name: "Confirm change" }).click();
  await expect(page.getByTestId("holds-done")).toContainText("released");
  await expect(page.getByTestId("hold-row").filter({ hasText: "interaction_content" })).toHaveCount(
    0,
  );
});

test("a dry run erasure shows its outcome, and a real one needs the action typed", async ({
  page,
}) => {
  await actAs(page, "Admin");
  await page.goto("/admin/lifecycle");
  await page.getByRole("button", { name: "New request" }).click();
  const dialog = page.getByTestId("change-confirm-dialog");
  await expect(dialog.getByLabel(/Dry run/)).toBeChecked();
  await dialog.getByLabel(/Subject id/).fill("synthetic-subject-e2e");
  await dialog.getByRole("button", { name: "Confirm change" }).click();
  await expect(page.getByTestId("request-result")).toContainText("nothing is deleted");
  await expect(page.getByTestId("request-row").first()).toContainText("dry run");
  await expect(page.getByTestId("request-row").first()).toContainText("No change was made");
  // The page never shows the subject id.
  await expect(page.locator("body")).not.toContainText("synthetic-subject-e2e");

  await page.getByRole("button", { name: "New request" }).click();
  const real = page.getByTestId("change-confirm-dialog");
  await real.getByLabel(/Subject id/).fill("synthetic-subject-real");
  await real.getByLabel(/Dry run/).uncheck();
  await expect(real).toContainText("Deletion cannot be undone");
  await expect(real.getByRole("button", { name: "Confirm change" })).toBeDisabled();
  await real.getByTestId("typed-confirmation").fill("erase_subject");
  await real.getByRole("button", { name: "Confirm change" }).click();
  await expect(page.getByTestId("request-result")).toBeVisible();
  await expect(page.locator("body")).not.toContainText("synthetic-subject-real");
});

test("a caller without the permission sees the forbidden state", async ({ page }) => {
  await actAs(page, "Auditor");
  await page.goto("/admin/lifecycle");
  await expect(page.getByTestId("forbidden-state")).toBeVisible();
  await expect(page.getByTestId("hold-row")).toHaveCount(0);
  expect(await axeViolations(page)).toEqual([]);
});
