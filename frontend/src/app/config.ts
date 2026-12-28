/** Runtime configuration (C7): fetched from /config.json at startup, validated by hand. */

import { isLayoutId, type LayoutId } from "../design-system/layouts";
import { isUiStyleId, type UiStyleId } from "../design-system/styles";
import { isThemeName, isThemePackId } from "../design-system/theme-store";
import type { ThemeName } from "../design-system/tokens";

export const CLOUDS = ["commercial", "government"] as const;
export type Cloud = (typeof CLOUDS)[number];

/** The `identity` block (PRP-93): which sign-in this deployment uses. */
export type IdentityConfig =
  | { readonly kind: "entra"; readonly tenantId: string; readonly clientId: string }
  | {
      readonly kind: "oidc";
      /** Issuer URL; https, or http on this machine for local development. */
      readonly authority: string;
      readonly clientId: string;
      readonly scope: string;
      readonly redirectPath: string;
    };

export interface AppConfig {
  readonly cloud: Cloud;
  /** Entra tenant; empty when `identity.kind` is `oidc`. */
  readonly tenantId: string;
  readonly clientId: string;
  readonly apiBaseUrl: string;
  readonly apiScope: string;
  /** Absent when config.json has only the top-level `tenantId` and `clientId`: that is Entra. */
  readonly identity?: IdentityConfig;
  /** Deployment default theme pack id. Presentation only; a user's saved choice wins. */
  readonly defaultThemePack?: string;
  /** Deployment default theme mode. Presentation only; a user's saved choice wins. */
  readonly defaultThemeMode?: ThemeName;
  /** Deployment default UI style id. Presentation only; a user's saved choice wins. */
  readonly defaultUiStyle?: UiStyleId;
  /** Deployment default layout id (PRP-142). Presentation only; a user's saved choice wins. */
  readonly defaultLayout?: LayoutId;
}

export class ConfigError extends Error {
  readonly problems: readonly string[];

  constructor(problems: readonly string[]) {
    super(`Invalid application configuration: ${problems.join("; ")}`);
    this.name = "ConfigError";
    this.problems = problems;
  }
}

const STRING_FIELDS = ["tenantId", "clientId", "apiBaseUrl", "apiScope"] as const;
const DEFAULT_REDIRECT_PATH = "/";
const LOOPBACK_HOSTS: readonly string[] = ["127.0.0.1", "localhost", "[::1]"];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isCloud(value: unknown): value is Cloud {
  return typeof value === "string" && (CLOUDS as readonly string[]).includes(value);
}

/** An issuer URL the browser may be sent to: https, or http on a loopback host. */
function isAuthority(value: string): boolean {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return false;
  }
  const secure =
    url.protocol === "https:" ||
    (url.protocol === "http:" && LOOPBACK_HOSTS.includes(url.hostname));
  return secure && !/[?#\s]/.test(value) && url.username === "" && url.password === "";
}

/** One absolute path of this origin: no scheme-relative `//host`, query, fragment or escape. */
function isRedirectPath(value: string): boolean {
  // Each segment is matched once, so a long segment with a bad last character fails in linear time.
  return /^\/(?:[A-Za-z0-9._~-]+(?:\/[A-Za-z0-9._~-]+)*\/?)?$/.test(value);
}

/** Validates the `identity` block; `undefined` when absent or after reporting its problems. */
function parseIdentity(
  raw: unknown,
  cloud: unknown,
  problems: string[],
): IdentityConfig | undefined {
  if (raw === undefined) return undefined;
  if (!isRecord(raw)) {
    problems.push('"identity" must be an object');
    return undefined;
  }
  const before = problems.length;
  const text = (field: string): string => {
    const value = raw[field];
    if (typeof value === "string" && value.trim() !== "") return value.trim();
    problems.push(`"identity.${field}" must be a non-empty string`);
    return "";
  };
  if (raw["kind"] === "entra") {
    const identity = {
      kind: "entra",
      tenantId: text("tenantId"),
      clientId: text("clientId"),
    } as const;
    return problems.length === before ? identity : undefined;
  }
  if (raw["kind"] !== "oidc") {
    problems.push('"identity.kind" must be "entra" or "oidc"');
    return undefined;
  }
  if (cloud === "government") {
    problems.push('"identity.kind" "oidc" is not available with "cloud" "government"');
  }
  const authority = text("authority");
  if (authority !== "" && !isAuthority(authority)) {
    problems.push('"identity.authority" must be an https URL without query or fragment');
  }
  const clientId = text("clientId");
  const scope = text("scope");
  if (scope !== "" && !scope.split(/\s+/).includes("openid")) {
    problems.push('"identity.scope" must include "openid"');
  }
  const redirectPath =
    raw["redirectPath"] === undefined ? DEFAULT_REDIRECT_PATH : text("redirectPath");
  if (redirectPath !== "" && !isRedirectPath(redirectPath)) {
    problems.push('"identity.redirectPath" must be a plain path that starts with "/"');
  }
  return problems.length === before
    ? { kind: "oidc", authority, clientId, scope, redirectPath }
    : undefined;
}

/** The top-level sign-in fields that an `identity` block replaces, whichever kind it names. */
function topLevelFromIdentity(raw: Record<string, unknown>): Record<string, unknown> {
  const identity = raw["identity"];
  if (!isRecord(identity)) return raw;
  if (identity["kind"] === "entra") {
    return { ...raw, tenantId: identity["tenantId"], clientId: identity["clientId"] };
  }
  return { ...raw, clientId: identity["clientId"], apiScope: identity["scope"] };
}

/** Validates an untrusted value into an AppConfig, or throws ConfigError listing every problem. */
export function parseConfig(input: unknown): AppConfig {
  if (!isRecord(input)) throw new ConfigError(["config must be a JSON object"]);
  const problems: string[] = [];
  const identity = parseIdentity(input["identity"], input["cloud"], problems);
  const raw = topLevelFromIdentity(input);
  // Fields the identity block supplies (or, for oidc, that do not apply) are reported above only.
  const block = input["identity"];
  let covered: readonly string[] = [];
  if (isRecord(block) && block["kind"] === "entra") covered = ["tenantId", "clientId"];
  else if (block !== undefined) covered = ["tenantId", "clientId", "apiScope"];

  if (raw["cloud"] === undefined) {
    problems.push('"cloud" is required (commercial or government)');
  } else if (!isCloud(raw["cloud"])) {
    problems.push('"cloud" must be "commercial" or "government"');
  }

  const strings: Record<string, string> = {};
  for (const field of STRING_FIELDS) {
    const value = raw[field];
    if (typeof value !== "string" || value.trim() === "") {
      if (!covered.includes(field)) problems.push(`"${field}" must be a non-empty string`);
    } else {
      strings[field] = value.trim();
    }
  }

  const themePack = raw["defaultThemePack"];
  if (themePack !== undefined && !isThemePackId(themePack)) {
    problems.push('"defaultThemePack" must be the id of a known theme pack');
  }
  const themeMode = raw["defaultThemeMode"];
  if (themeMode !== undefined && !isThemeName(themeMode)) {
    problems.push('"defaultThemeMode" must be "light", "dark" or "high-contrast"');
  }

  const uiStyle = raw["defaultUiStyle"];
  if (uiStyle !== undefined && !isUiStyleId(uiStyle)) {
    problems.push('"defaultUiStyle" must be "ops-console" or "enterprise-fluent"');
  }

  const layout = raw["defaultLayout"];
  if (layout !== undefined && !isLayoutId(layout)) {
    problems.push('"defaultLayout" must be "console", "briefing" or "map"');
  }

  const cloud = raw["cloud"];
  if (problems.length > 0 || !isCloud(cloud)) throw new ConfigError(problems);

  return {
    cloud,
    tenantId: identity?.kind === "oidc" ? "" : (strings["tenantId"] ?? ""),
    clientId: strings["clientId"] ?? "",
    apiBaseUrl: strings["apiBaseUrl"] ?? "",
    apiScope: strings["apiScope"] ?? "",
    ...(identity === undefined ? {} : { identity }),
    ...(isThemePackId(themePack) ? { defaultThemePack: themePack } : {}),
    ...(isThemeName(themeMode) ? { defaultThemeMode: themeMode } : {}),
    ...(isUiStyleId(uiStyle) ? { defaultUiStyle: uiStyle } : {}),
    ...(isLayoutId(layout) ? { defaultLayout: layout } : {}),
  };
}

/** Local-dev defaults from VITE_NS_* (non-secret). Only used when running the dev server. */
export function devDefaults(
  env: Record<string, unknown> = import.meta.env,
): Record<string, unknown> {
  if (env["DEV"] !== true) return {};
  const map: Record<string, string> = {
    cloud: "VITE_NS_CLOUD",
    tenantId: "VITE_NS_TENANT_ID",
    clientId: "VITE_NS_CLIENT_ID",
    apiBaseUrl: "VITE_NS_API_BASE_URL",
    apiScope: "VITE_NS_API_SCOPE",
  };
  const out: Record<string, unknown> = {};
  for (const [field, key] of Object.entries(map)) {
    const value = env[key];
    if (typeof value === "string" && value !== "") out[field] = value;
  }
  return out;
}

export type FetchLike = (input: string) => Promise<Pick<Response, "ok" | "status" | "json">>;

/** Fetches and validates config.json; file values win over dev defaults. */
export async function loadConfig(
  fetchImpl: FetchLike = (input) => fetch(input, { cache: "no-store" }),
  url = "/config.json",
  defaults: Record<string, unknown> = devDefaults(),
): Promise<AppConfig> {
  let body: unknown;
  try {
    const response = await fetchImpl(url);
    if (!response.ok) throw new ConfigError([`${url} returned HTTP ${response.status}`]);
    body = await response.json();
  } catch (error) {
    if (error instanceof ConfigError) throw error;
    throw new ConfigError([`${url} could not be loaded or is not valid JSON`]);
  }
  if (!isRecord(body)) throw new ConfigError(["config must be a JSON object"]);
  return parseConfig({ ...defaults, ...body });
}
