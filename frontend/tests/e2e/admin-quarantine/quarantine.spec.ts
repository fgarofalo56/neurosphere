import { expect, test } from "../../e2e-support/fixtures.ts";
import {
  QUARANTINE_DOC_HASHED,
  QUARANTINE_DOC_PAYLOAD,
  QUARANTINE_SHA256,
} from "../../mock-api/features/admin-quarantine.ts";
import { actAsAdmin, axeViolations } from "../admin-sources/support.ts";

// PRP-79 item 4: the read-only quarantine page (synthetic mock data only).

test("an admin sees the records, the reasons, the truncated notice and the CLI note", async ({
  page,
}) => {
  await actAsAdmin(page);
  await page.goto("/admin/quarantine");
  await expect(page.getByTestId("quarantine-row")).toHaveCount(2);
  await expect(page.getByTestId("quarantine-truncated")).toBeVisible();
  await expect(page.getByTestId("quarantine-reason-guide")).toContainText("invalid_wire");
  await expect(page.getByTestId("quarantine-replay-cli-note")).toContainText("command-line");
  await expect(page.getByRole("button", { name: /replay/i })).toHaveCount(0);
  expect(await axeViolations(page)).toEqual([]);

  // Paging with the cursor reaches the third record.
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(page.getByTestId("quarantine-row")).toHaveCount(1);
  await expect(page.getByTestId("quarantine-truncated")).toHaveCount(0);
});

test("the detail shows the payload as text and the replay command", async ({ page }) => {
  await actAsAdmin(page);
  await page.goto("/admin/quarantine");
  await page.getByRole("button", { name: `View ${QUARANTINE_DOC_PAYLOAD}` }).click();
  const detail = page.getByTestId("quarantine-detail");
  await expect(detail).toBeVisible();
  // Markup in a payload is text, never an element.
  await expect(detail.getByTestId("quarantine-payload")).toContainText("<b>not markup</b>");
  await expect(detail.getByTestId("quarantine-payload").locator("b")).toHaveCount(0);
  await expect(detail.getByTestId("quarantine-replay-command")).toContainText(
    `python scripts/replay/replay.py replay --id ${QUARANTINE_DOC_PAYLOAD}`,
  );
  expect(await axeViolations(page)).toEqual([]);
});

test("a record without a parsed payload shows its hash and size", async ({ page }) => {
  await actAsAdmin(page);
  await page.goto("/admin/quarantine");
  await page.getByRole("button", { name: `View ${QUARANTINE_DOC_HASHED}` }).click();
  await expect(page.getByTestId("quarantine-sha256")).toHaveText(QUARANTINE_SHA256);
  await expect(page.getByTestId("quarantine-size")).toHaveText("2048 bytes");
});

test("the filters narrow the list and an unmatched date is an empty state", async ({ page }) => {
  await actAsAdmin(page);
  await page.goto("/admin/quarantine");
  await page.getByLabel("Reason").selectOption("retry_budget_exhausted");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page.getByTestId("quarantine-row")).toHaveCount(1);

  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(page.getByTestId("quarantine-row")).toHaveCount(2);
  await page.getByLabel("Quarantined on (UTC date)").fill("2020-01-01");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page.getByTestId("empty-state")).toBeVisible();
});

test("the page is keyboard operable", async ({ page }) => {
  await actAsAdmin(page);
  await page.goto("/admin/quarantine");
  await expect(page.getByTestId("quarantine-row")).toHaveCount(2);
  const view = page.getByRole("button", { name: `View ${QUARANTINE_DOC_PAYLOAD}` });
  await view.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("quarantine-detail")).toBeVisible();
  const close = page.getByRole("button", { name: "Close detail" });
  await close.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("quarantine-detail")).toHaveCount(0);
});

test("a viewer token gets the forbidden state", async ({ page }) => {
  await page.goto("/admin/quarantine");
  await expect(page.getByTestId("forbidden-state").first()).toBeVisible();
});
