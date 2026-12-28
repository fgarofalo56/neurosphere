import { describe, expect, it } from "vitest";
import { ConfigError, loadConfig, parseConfig, type FetchLike } from "./config";

const valid = {
  cloud: "government",
  tenantId: "tenant",
  clientId: "client",
  apiBaseUrl: "https://api.example.test",
  apiScope: "api://x/access",
};

function fetchOf(body: unknown, ok = true, status = 200): FetchLike {
  return () => Promise.resolve({ ok, status, json: () => Promise.resolve(body) });
}

describe("parseConfig", () => {
  it("accepts both supported clouds", () => {
    expect(parseConfig(valid).cloud).toBe("government");
    expect(parseConfig({ ...valid, cloud: "commercial" }).cloud).toBe("commercial");
  });

  it("rejects a missing cloud", () => {
    expect(() => parseConfig({ ...valid, cloud: undefined })).toThrow(ConfigError);
  });

  it("rejects an unknown cloud", () => {
    expect(() => parseConfig({ ...valid, cloud: "china" })).toThrow(/cloud/);
  });

  it("rejects empty or missing string fields and lists every problem", () => {
    try {
      parseConfig({ cloud: "commercial", tenantId: "", clientId: 5 });
      expect.unreachable();
    } catch (error) {
      expect(error).toBeInstanceOf(ConfigError);
      expect((error as ConfigError).problems).toHaveLength(4);
    }
  });

  it("rejects non-objects", () => {
    expect(() => parseConfig(null)).toThrow(ConfigError);
    expect(() => parseConfig([])).toThrow(ConfigError);
  });
});

describe("identity block (PRP-93)", () => {
  const base = { cloud: "commercial", apiBaseUrl: "https://api.example.test" };
  const oidc = {
    kind: "oidc",
    authority: "https://idp.example.test/realms/ns",
    clientId: "ns-web",
    scope: "openid profile",
    redirectPath: "/signed-in",
  };

  function problemsOf(raw: unknown): readonly string[] {
    try {
      parseConfig(raw);
    } catch (error) {
      if (error instanceof ConfigError) return error.problems;
      throw error;
    }
    return [];
  }

  it("leaves a legacy config exactly as it was", () => {
    expect(parseConfig(valid)).toEqual(valid);
  });

  it("reads kind entra into the fields MSAL uses", () => {
    const identity = { kind: "entra", tenantId: "t", clientId: "c" };
    expect(parseConfig({ ...base, apiScope: "api://x/access", identity })).toMatchObject({
      tenantId: "t",
      clientId: "c",
      apiScope: "api://x/access",
      identity,
    });
  });

  it("reads kind oidc without any Entra field", () => {
    expect(parseConfig({ ...base, identity: oidc })).toEqual({
      ...base,
      tenantId: "",
      clientId: "ns-web",
      apiScope: "openid profile",
      identity: oidc,
    });
  });

  it("defaults the redirect path to the start page", () => {
    const identity = { ...oidc, redirectPath: undefined };
    expect(parseConfig({ ...base, identity }).identity).toMatchObject({ redirectPath: "/" });
  });

  it("allows an http issuer on this machine only", () => {
    const at = (authority: string) => problemsOf({ ...base, identity: { ...oidc, authority } });
    expect(at("http://127.0.0.1:28080/realms/ns")).toEqual([]);
    expect(at("http://idp.example.test/realms/ns")).toHaveLength(1);
    expect(at("http://127.0.0.1.evil.example/")).toHaveLength(1);
  });

  it.each([
    ["not an object", "oidc", /"identity" must be an object/],
    ["unknown kind", { kind: "saml" }, /identity.kind/],
    ["no kind", { ...oidc, kind: undefined }, /identity.kind/],
    ["no authority", { ...oidc, authority: "" }, /identity.authority/],
    ["authority not a URL", { ...oidc, authority: "idp" }, /identity.authority/],
    ["script authority", { ...oidc, authority: "javascript:alert(1)" }, /identity.authority/],
    [
      "authority with query",
      { ...oidc, authority: "https://i.example/?a=b" },
      /identity.authority/,
    ],
    ["authority with user", { ...oidc, authority: "https://u@i.example/" }, /identity.authority/],
    ["no client id", { ...oidc, clientId: 5 }, /identity.clientId/],
    ["no openid scope", { ...oidc, scope: "profile" }, /openid/],
    ["foreign redirect", { ...oidc, redirectPath: "//evil.example" }, /identity.redirectPath/],
    ["absolute redirect", { ...oidc, redirectPath: "https://e.example" }, /identity.redirectPath/],
    [
      "long redirect segment with a bad last character",
      { ...oidc, redirectPath: `/${"a".repeat(60)}?` },
      /identity.redirectPath/,
    ],
    ["redirect with an empty segment", { ...oidc, redirectPath: "/a//b" }, /identity.redirectPath/],
    ["entra without tenant", { kind: "entra", clientId: "c" }, /identity.tenantId/],
  ])("reports %s once", (_name, identity, message) => {
    const problems = problemsOf({ ...base, apiScope: "s", identity });
    expect(problems).toHaveLength(1);
    expect(problems[0]).toMatch(message);
  });

  it("refuses oidc in the government cloud", () => {
    expect(problemsOf({ ...base, cloud: "government", identity: oidc })).toEqual([
      '"identity.kind" "oidc" is not available with "cloud" "government"',
    ]);
  });
});

describe("loadConfig", () => {
  it("loads a valid config", async () => {
    await expect(loadConfig(fetchOf(valid), "/config.json", {})).resolves.toMatchObject({
      cloud: "government",
    });
  });

  it("fills gaps from dev defaults but file values win", async () => {
    const config = await loadConfig(
      fetchOf(Object.fromEntries(Object.entries(valid).filter(([key]) => key !== "clientId"))),
      "/config.json",
      { clientId: "dev", tenantId: "ignored" },
    );
    expect(config.clientId).toBe("dev");
    expect(config.tenantId).toBe("tenant");
  });

  it("fails on HTTP errors, bad JSON and unknown cloud", async () => {
    await expect(loadConfig(fetchOf({}, false, 404), "/config.json", {})).rejects.toThrow(/404/);
    const badJson: FetchLike = () =>
      Promise.resolve({ ok: true, status: 200, json: () => Promise.reject(new Error("x")) });
    await expect(loadConfig(badJson, "/config.json", {})).rejects.toThrow(ConfigError);
    await expect(
      loadConfig(fetchOf({ ...valid, cloud: "mars" }), "/config.json", {}),
    ).rejects.toThrow(/cloud/);
  });
});

describe("theme defaults", () => {
  it("accepts a known default pack and mode", () => {
    const config = parseConfig({
      ...valid,
      defaultThemePack: "sample-agency",
      defaultThemeMode: "dark",
    });
    expect(config.defaultThemePack).toBe("sample-agency");
    expect(config.defaultThemeMode).toBe("dark");
  });

  it("leaves them undefined when absent", () => {
    const config = parseConfig(valid);
    expect(config.defaultThemePack).toBeUndefined();
    expect(config.defaultThemeMode).toBeUndefined();
  });

  it("rejects an unknown pack or mode", () => {
    expect(() => parseConfig({ ...valid, defaultThemePack: "nope" })).toThrow(/defaultThemePack/);
    expect(() => parseConfig({ ...valid, defaultThemeMode: "sepia" })).toThrow(/defaultThemeMode/);
  });

  it("accepts a known default UI style and leaves it undefined when absent", () => {
    expect(parseConfig({ ...valid, defaultUiStyle: "enterprise-fluent" }).defaultUiStyle).toBe(
      "enterprise-fluent",
    );
    expect(parseConfig({ ...valid, defaultUiStyle: "ops-console" }).defaultUiStyle).toBe(
      "ops-console",
    );
    expect(parseConfig(valid).defaultUiStyle).toBeUndefined();
  });

  it("rejects an unknown UI style", () => {
    expect(() => parseConfig({ ...valid, defaultUiStyle: "neon" })).toThrow(/defaultUiStyle/);
    expect(() => parseConfig({ ...valid, defaultUiStyle: 3 })).toThrow(/defaultUiStyle/);
  });

  it("accepts a known default layout and leaves it undefined when absent (PRP-142)", () => {
    for (const id of ["console", "briefing", "map"] as const) {
      expect(parseConfig({ ...valid, defaultLayout: id }).defaultLayout).toBe(id);
    }
    expect(parseConfig(valid).defaultLayout).toBeUndefined();
  });

  it("rejects an unknown default layout", () => {
    expect(() => parseConfig({ ...valid, defaultLayout: "dashboard" })).toThrow(/defaultLayout/);
    expect(() => parseConfig({ ...valid, defaultLayout: "classic" })).toThrow(/defaultLayout/);
    expect(() => parseConfig({ ...valid, defaultLayout: 1 })).toThrow(/defaultLayout/);
  });
});
