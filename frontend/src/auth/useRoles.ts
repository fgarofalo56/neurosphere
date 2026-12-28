import { parseRoles, rolesLabel, type NsRole } from "./roles";
import { useAccount } from "./useAccount";

export interface RolesView {
  readonly roles: readonly NsRole[];
  readonly label: string;
  readonly hasRoles: boolean;
}

/**
 * Reads the ID-token `roles` claim for DISPLAY and navigation visibility only.
 * Claims never grant access; the API decides authorization server-side.
 */
export function useRoles(): RolesView {
  const roles = parseRoles(useAccount()?.roles);
  return { roles, label: rolesLabel(roles), hasRoles: roles.length > 0 };
}
