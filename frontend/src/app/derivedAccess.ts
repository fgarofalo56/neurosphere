import { useMemo } from "react";
import { createQueryHook } from "../api/index.js";
import { NS_ROLES, type NsRole } from "../auth/roles";

/**
 * The caller's DERIVED access for navigation hints: the roles and permissions the server derived
 * for this token (`GET /api/v1/me/access`), never the raw ID-token role claims. Hiding an entry
 * is not authorization; the API still decides every request.
 */
export const ME_ACCESS_PATH = "/api/v1/me/access";

interface MeAccessBody {
  readonly roles?: readonly { readonly role?: string }[];
  readonly permissions?: readonly string[];
}

/** Same query key and params as the admin "My access" panel, so the two share one request. */
const useMeAccess = createQueryHook<null, MeAccessBody>({
  key: "me-access",
  fetcher: (client, _params, signal) => client.get<MeAccessBody>(ME_ACCESS_PATH, undefined, signal),
});

/** Backend role names mapped to the display roles the workspace entries are keyed by. */
const BACKEND_ROLES: Readonly<Record<string, NsRole>> = {
  viewer: "Viewer",
  analyst: "Analyst",
  domain_steward: "Steward",
  admin: "Admin",
  security_auditor: "Auditor",
};

export interface DerivedAccess {
  /** True once the server answered; false while loading or when the read failed. */
  readonly known: boolean;
  /** Display roles the server derived; empty until known or when the read failed. */
  readonly roles: readonly NsRole[];
  /** Permissions of the derived roles; empty until known or when the read failed. */
  readonly permissions: ReadonlySet<string>;
}

const NONE: DerivedAccess = { known: false, roles: [], permissions: new Set<string>() };

/** Pure mapping of a `/me/access` body, exported for tests. */
export function derivedAccessOf(body: MeAccessBody | undefined): DerivedAccess {
  // A body without a permissions list is not a `/me/access` answer: treat it as unknown.
  if (body === undefined || !Array.isArray(body.permissions)) return NONE;
  const found = new Set<NsRole>();
  for (const entry of body.roles ?? []) {
    const role = entry.role === undefined ? undefined : BACKEND_ROLES[entry.role];
    if (role !== undefined) found.add(role);
  }
  return {
    known: true,
    roles: NS_ROLES.filter((r) => found.has(r)),
    permissions: new Set(body.permissions),
  };
}

export function useDerivedAccess(): DerivedAccess {
  const query = useMeAccess(null);
  return useMemo(() => derivedAccessOf(query.data), [query.data]);
}
