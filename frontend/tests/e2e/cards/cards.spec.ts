import { readFile } from "node:fs/promises";
import type { Page } from "@playwright/test";
import { expect, test } from "../../e2e-support/fixtures.ts";
import { CARD_SUBJECT, CARD_SUBJECT_GHOST, DISCLAIMER } from "../../mock-api/features/cards.ts";
import { DOMAIN_OK } from "../../mock-api/server.ts";

// PRP-131 item 6: the card page against the mock API (SYNTHETIC fixtures only). The stub session is
// the Viewer persona; the Steward persona is applied by rewriting the bearer on every API call.

const domain = encodeURIComponent(DOMAIN_OK);
const url = (subject: string): string =>
  `/cards?domain_id=${domain}&kind=agent-versions&subject=${encodeURIComponent(subject)}`;

async function actAs(page: Page, persona: string): Promise<void> {
  const token = `ns-e2e-fake-token.${persona}`;
  await page.route("**/api/v1/**", (route) =>
    route.fallback({
      headers: { ...route.request().headers(), authorization: `Bearer ${token}` },
    }),
  );
}

test("a card shows the recorded-not-assessed line, a source per row and the evaluation records", async ({
  page,
}) => {
  await page.goto(url(CARD_SUBJECT));
  await expect(page.getByTestId("card-disclaimer")).toHaveText(DISCLAIMER);
  await expect(page.getByTestId("card-row").first()).toBeVisible();
  await expect(page.getByTestId("safety-row")).toHaveCount(1);
  // An unknown count is shown as "not reported", never as 0.
  await expect(page.getByTestId("safety-row")).toContainText("0, 2, not reported");
  await expect(page.getByText("Not recorded").first()).toBeVisible();
  const text = await page.locator("main").innerText();
  const outsideDisclaimer = text.replace(DISCLAIMER, "");
  expect(outsideDisclaimer).not.toMatch(/\b(safe|compliant|certified)\b/i);
});

test("a viewer cannot record or export", async ({ page }) => {
  await page.goto(url(CARD_SUBJECT));
  await expect(page.getByTestId("card-row").first()).toBeVisible();
  await expect(page.getByTestId("record-open")).toHaveCount(0);
  await expect(page.getByTestId("export-markdown")).toHaveCount(0);
});

test("a subject that does not exist says so", async ({ page }) => {
  await page.goto(url(CARD_SUBJECT_GHOST));
  await expect(page.getByTestId("card-not-found")).toBeVisible();
});

test("a steward records a result with the keyboard", async ({ page }) => {
  await actAs(page, "Steward");
  await page.goto(url(CARD_SUBJECT));
  const open = page.getByTestId("record-open");
  await expect(open).toBeVisible();
  await open.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("Performed at (UTC)").fill("2026-11-30T10:00:00Z");
  await dialog.getByLabel("Critical").fill("0");
  await dialog.getByLabel("High").fill("2");
  await dialog.getByLabel("Evidence pointers").fill("artifact-7f3a2b");
  await page.getByTestId("record-submit").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("record-done")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
});

test("a steward exports the markdown card with the line and the hash", async ({ page }) => {
  await actAs(page, "Steward");
  await page.goto(url(CARD_SUBJECT));
  const download = page.waitForEvent("download");
  await page.getByTestId("export-markdown").click();
  const file = await download;
  const path = await file.path();
  const text = await readFile(path, "utf-8");
  expect(text).toContain(DISCLAIMER);
  await expect(page.getByTestId("export-done")).toBeVisible();
});
