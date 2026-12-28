// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { User } from "oidc-client-ts";
import { createStubAuthClient } from "../../tests/e2e-support/stubMsal";
import { createAuthClient, type IdentitySource } from "./AuthClient";
import { AuthProvider } from "./AuthProvider";
import { createOidcAuthClient, type OidcUserManager } from "./oidcClient";
import { getToken, signOut } from "./token";
import { useRoles } from "./useRoles";

const TENANT = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0";
const entra: IdentitySource = {
  cloud: "commercial",
  tenantId: TENANT,
  clientId: "c1",
  apiScope: "api://ns/access",
};
const oidcIdentity = {
  kind: "oidc",
  authority: "https://idp.example.test/realms/ns",
  clientId: "ns-web",
  scope: "openid",
  redirectPath: "/",
} as const;
const oidc: IdentitySource = { ...entra, tenantId: "", identity: oidcIdentity };

const SIGNED_IN = {
  access_token: "oidc-access",
  expires_in: 300,
  profile: { iss: oidcIdentity.authority, sub: "s1", roles: ["Analyst"] },
} as unknown as User;

function oidcClient(stored: User | null) {
  const manager = {
    getUser: vi.fn(() => Promise.resolve(stored)),
    signinRedirect: vi.fn(() => Promise.resolve()),
    signinRedirectCallback: vi.fn(() => Promise.reject(new Error("unused"))),
    signinSilent: vi.fn(() => Promise.resolve(null)),
    signoutRedirect: vi.fn(() => Promise.resolve()),
    removeUser: vi.fn(() => Promise.resolve()),
  } satisfies OidcUserManager;
  return { manager, client: createOidcAuthClient(oidcIdentity, manager) };
}

function Roles() {
  return <p>roles: {useRoles().label}</p>;
}

afterEach(cleanup);

describe("createAuthClient", () => {
  it("means Entra without an identity block and with kind entra", () => {
    expect(createAuthClient(entra).kind).toBe("entra");
    expect(createAuthClient({ ...entra, identity: { kind: "entra" } }).kind).toBe("entra");
  });

  it("builds the OIDC client for kind oidc", () => {
    expect(createAuthClient(oidc).kind).toBe("oidc");
  });
});

describe("AuthProvider with an AuthClient", () => {
  it("runs the MSAL client through the same seam", async () => {
    render(
      <AuthProvider config={entra} client={createStubAuthClient(["Steward"])}>
        <Roles />
      </AuthProvider>,
    );
    expect(await screen.findByText("roles: Steward")).toBeTruthy();
    await expect(getToken()).resolves.toBe("ns-e2e-fake-token.Steward");
  });

  it("shows the app to an OIDC session and gives its token", async () => {
    const { client, manager } = oidcClient(SIGNED_IN);
    render(
      <AuthProvider config={oidc} client={client}>
        <Roles />
      </AuthProvider>,
    );
    expect(await screen.findByText("roles: Analyst")).toBeTruthy();
    await expect(getToken()).resolves.toBe("oidc-access");
    expect(manager.signinRedirect).not.toHaveBeenCalled();
  });

  it("sends an anonymous visitor to the issuer and hides the app", async () => {
    const { client, manager } = oidcClient(null);
    render(
      <AuthProvider config={oidc} client={client}>
        <p>secret content</p>
      </AuthProvider>,
    );
    await waitFor(() => expect(manager.signinRedirect).toHaveBeenCalledTimes(1));
    expect(screen.queryByText("secret content")).toBeNull();
  });

  it("waits for a click after signing out", async () => {
    const { client, manager } = oidcClient(SIGNED_IN);
    render(
      <AuthProvider config={oidc} client={client}>
        <p>secret content</p>
      </AuthProvider>,
    );
    await screen.findByText("secret content");
    await signOut();
    expect(manager.signoutRedirect).toHaveBeenCalledTimes(1);
    const button = await screen.findByRole("button", { name: "Sign in" });
    expect(screen.queryByText("secret content")).toBeNull();
    expect(manager.signinRedirect).not.toHaveBeenCalled();
    fireEvent.click(button);
    await waitFor(() => expect(manager.signinRedirect).toHaveBeenCalledTimes(1));
  });

  it("reports a failed sign-in without details", async () => {
    const { client, manager } = oidcClient(null);
    manager.getUser.mockRejectedValue(new Error("internal detail"));
    render(
      <AuthProvider config={oidc} client={client}>
        <p>secret content</p>
      </AuthProvider>,
    );
    expect(await screen.findByRole("heading", { name: "Sign-in failed" })).toBeTruthy();
    expect(document.body.textContent).not.toContain("internal detail");
  });

  it("ignores a prepared client of the other kind", async () => {
    render(
      <AuthProvider config={oidc} client={createStubAuthClient(["Admin"])}>
        <Roles />
      </AuthProvider>,
    );
    await Promise.resolve();
    expect(screen.queryByText("roles: Admin")).toBeNull();
  });
});
