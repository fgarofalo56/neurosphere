/**
 * A fake OpenID provider answered by Playwright routes (PRP-93). The app runs its real
 * `oidc-client-ts` client against it: discovery, authorization with PKCE, code exchange and
 * end session. Nothing leaves the browser; the host is under `.invalid`.
 *
 * The access token is the same obviously fake string the MSAL stub uses, so the mock API reads
 * the role from its suffix. The ID token is unsigned: the browser library does not verify it,
 * and the API never sees it.
 */
import { createHash } from "node:crypto";
import type { Page, Route } from "@playwright/test";
import { MOCK_OIDC_AUTHORITY } from "../mock-api/server.ts";

export const FAKE_IDP_SUBJECT = "e2e-oidc-subject";

export interface FakeIdp {
  /** Authorization requests, in order. */
  readonly authorizations: URLSearchParams[];
  /** Code exchanges whose verifier matched the challenge. */
  exchanges: number;
  signOuts: number;
}

function segment(value: unknown): string {
  return Buffer.from(JSON.stringify(value)).toString("base64url");
}

function escapeHtml(value: string): string {
  return value.replaceAll("&", "&amp;").replaceAll('"', "&quot;").replaceAll("<", "&lt;");
}

/** Installs the provider on `page`; `role` is the display and mock API role. */
export async function installFakeIdp(page: Page, role = "Viewer"): Promise<FakeIdp> {
  const idp: FakeIdp = { authorizations: [], exchanges: 0, signOuts: 0 };
  const issued = new Map<string, URLSearchParams>();

  const metadata = {
    issuer: MOCK_OIDC_AUTHORITY,
    authorization_endpoint: `${MOCK_OIDC_AUTHORITY}/auth`,
    token_endpoint: `${MOCK_OIDC_AUTHORITY}/token`,
    end_session_endpoint: `${MOCK_OIDC_AUTHORITY}/logout`,
    jwks_uri: `${MOCK_OIDC_AUTHORITY}/certs`,
  };
  const html = (route: Route, body: string) =>
    route.fulfill({ contentType: "text/html", body: `<!doctype html><title>IdP</title>${body}` });
  const json = (route: Route, status: number, body: unknown) =>
    route.fulfill({ status, json: body, headers: { "access-control-allow-origin": "*" } });

  await page.route(`${MOCK_OIDC_AUTHORITY}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.href.slice(MOCK_OIDC_AUTHORITY.length).split("?")[0];
    if (path === "/.well-known/openid-configuration") return json(route, 200, metadata);
    if (path === "/auth") {
      idp.authorizations.push(url.searchParams);
      const code = `code-${idp.authorizations.length}`;
      issued.set(code, url.searchParams);
      const back = new URL(url.searchParams.get("redirect_uri") ?? "");
      back.searchParams.set("code", code);
      back.searchParams.set("state", url.searchParams.get("state") ?? "");
      return html(route, `<a href="${escapeHtml(back.href)}">Sign in as E2E user</a>`);
    }
    if (path === "/token") {
      const form = new URLSearchParams(request.postData() ?? "");
      const asked = issued.get(form.get("code") ?? "");
      issued.delete(form.get("code") ?? "");
      const challenge = createHash("sha256")
        .update(form.get("code_verifier") ?? "")
        .digest("base64url");
      if (asked === undefined || asked.get("code_challenge") !== challenge) {
        return json(route, 400, { error: "invalid_grant" });
      }
      idp.exchanges += 1;
      const now = Math.floor(Date.now() / 1000);
      const claims = {
        iss: MOCK_OIDC_AUTHORITY,
        sub: FAKE_IDP_SUBJECT,
        aud: asked.get("client_id"),
        iat: now,
        exp: now + 3600,
        roles: [role],
      };
      return json(route, 200, {
        access_token: `ns-e2e-fake-token.${role}`,
        id_token: `${segment({ alg: "none" })}.${segment(claims)}.`,
        token_type: "Bearer",
        expires_in: 3600,
        scope: asked.get("scope"),
      });
    }
    if (path === "/logout") {
      idp.signOuts += 1;
      return html(route, "<h1>Signed out at the provider</h1>");
    }
    return route.abort();
  });
  return idp;
}
