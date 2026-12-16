import { useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router";
import { useDerivedAccess } from "../../derivedAccess";
import { useDomainData, useSelectedDomain } from "../../domain";
import {
  groupNavItems,
  groupOfPath,
  isNavItemVisible,
  selectedNavTo,
  type NavItem,
} from "../../navigation";
import type { ShellModel } from "../contract";
import { COMPACT_QUERY } from "./constants";

/** True on narrow viewports, where the drawer becomes an overlay opened by the hamburger. */
export function useCompact(): boolean {
  const [compact, setCompact] = useState(() => matches());
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return undefined;
    const query = window.matchMedia(COMPACT_QUERY);
    const onChange = (): void => setCompact(query.matches);
    query.addEventListener("change", onChange);
    onChange();
    return () => query.removeEventListener("change", onChange);
  }, []);
  return compact;
}

function matches(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia(COMPACT_QUERY).matches;
}

const NO_PERMISSIONS: ReadonlySet<string> = new Set<string>();

/**
 * THE navigation model of every layout, computed once by `Shell.tsx`. Visibility comes from what
 * the server derived for this token plus the domain permissions, never raw token claims.
 * `items` is the already-visible list: layouts present it and never filter it again.
 */
export function useShellModel(items: readonly NavItem[]): ShellModel {
  // Navigation hints come from what the server derived for this token, never raw token claims.
  const derived = useDerivedAccess();
  const roles = derived.roles;
  const data = useDomainData();
  const domainPermissions = data?.permissions;
  const accessPermissions = derived.permissions;
  const permissions = useMemo(
    () =>
      domainPermissions === undefined && accessPermissions.size === 0
        ? undefined
        : new Set([...(domainPermissions ?? []), ...accessPermissions]),
    [domainPermissions, accessPermissions],
  );
  const compact = useCompact();
  const { pathname } = useLocation();
  const { domainId } = useSelectedDomain();

  const visible = useMemo(() => {
    const held = permissions ?? new Set<string>();
    return items.filter((item) => isNavItemVisible(item, { roles, permissions: held }));
  }, [items, roles, permissions]);
  const sections = useMemo(() => groupNavItems(visible), [visible]);
  const selectedTo = selectedNavTo(visible, pathname);
  const currentGroup = groupOfPath(sections, selectedTo);

  return useMemo<ShellModel>(
    () => ({
      items: visible,
      sections,
      selectedTo,
      currentGroup,
      access: derived,
      permissions: permissions ?? NO_PERMISSIONS,
      domainId,
      compact,
    }),
    [visible, sections, selectedTo, currentGroup, derived, permissions, domainId, compact],
  );
}
