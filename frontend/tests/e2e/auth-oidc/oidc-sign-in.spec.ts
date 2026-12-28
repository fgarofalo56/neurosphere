/** PRP-93: generic OIDC sign-in end to end on the mock API, with the real browser client. */
import { expect, test as base, type Page } from "@playwright/test";
import { installFakeIdp } from "../../e2e-support/fakeIdp";
import { MOCK_API_URL } from "../../e2e-support/fixtures";
import { mockPublicConfig } from "../../mock-api/server.ts";

const test = base.extend({
  page: async ({ page }, use) => {
    await page.route("**/config.json", (route) =>
      route.fulfill({ json: mockPublicConfig(MOCK_API_URL, "oidc") }),
    );
    await use(page);
  },
});

async function storedValues(page: Page, area: "localStorage" | "sessionStorage"): Promise<string> {
  return page.evaluate((name) => JSON.stringify({ ...window[name] }), area);
}

test("signs in with PKCE, loads two routes and signs out", async ({ page }) => {
  const idp = await installFakeIdp(page);
  await page.goto("/catalog");

  // An anonymous visitor lands at the provider, with a code request bound to a PKCE challenge.
  const signIn = page.getByRole("link", { name: "Sign in as E2E user" });
  await expect(signIn).toBeVisible();
  const asked = idp.authorizations[0];
  expect(asked?.get("response_type")).toBe("code");
  expect(asked?.get("code_challenge_method")).toBe("S256");
  expect(asked?.get("client_id")).toBe("neurosphere-web");
  expect(asked?.get("scope")).toBe("openid profile");

  // Back in the app: on the page first asked for, without the code in the address bar.
  // The dev server compiles the app shell on its first use, hence the longer wait.
  await signIn.click();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible({ timeout: 20_000 });
  await expect(page).toHaveURL(
    (url) => url.pathname === "/catalog" && url.searchParams.get("code") === null,
  );
  await expect(page.getByRole("button", { name: "Account: Viewer" })).toBeVisible();
  expect(idp.exchanges).toBe(1);

  // A second route with a full page load: the session is restored, no second sign-in.
  const recommendations = page.waitForResponse((r) => r.url().startsWith(`${MOCK_API_URL}/api/`));
  await page.goto("/recommendations");
  expect((await recommendations).request().headers()["authorization"]).toBe(
    "Bearer ns-e2e-fake-token.Viewer",
  );
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  expect(idp.authorizations).toHaveLength(1);

  // Tokens live in session storage only.
  expect(await storedValues(page, "sessionStorage")).toContain("ns-e2e-fake-token");
  const local = await storedValues(page, "localStorage");
  expect(local).not.toContain("ns-e2e-fake-token");
  expect(local).not.toContain("oidc.");

  await page.getByRole("button", { name: /^Account:/ }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Signed out at the provider" })).toBeVisible();
  expect(idp.signOuts).toBe(1);

  // The local session is gone too: coming back asks for a sign-in again.
  await page.goto("/catalog");
  await expect(signIn).toBeVisible();
});

test("a refused sign-in stops with a message instead of a redirect loop", async ({ page }) => {
  const idp = await installFakeIdp(page);
  await page.goto("/?error=access_denied&state=unknown");
  await expect(page.getByRole("heading", { name: "Sign-in failed" })).toBeVisible();
  expect(idp.authorizations).toHaveLength(0);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("link", { name: "Sign in as E2E user" })).toBeVisible();
});

test("an invalid identity block shows the configuration error page", async ({ page }) => {
  const config = mockPublicConfig(MOCK_API_URL, "oidc");
  const identity = { ...(config["identity"] as object), authority: "http://idp.invalid/" };
  await page.route("**/config.json", (route) => route.fulfill({ json: { ...config, identity } }));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Configuration error" })).toBeVisible();
  await expect(page.getByText('"identity.authority"')).toBeVisible();
});
