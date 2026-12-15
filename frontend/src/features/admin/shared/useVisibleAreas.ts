import { useMemo } from "react";
import { useDerivedAccess } from "../../../app/derivedAccess";
import { ADMIN_AREAS, type AdminArea } from "./areas";

/**
 * The admin areas the caller's derived permissions reach, so the console never links to an area
 * whose API answers 403. While the derived access is unknown (loading or unreadable) every area
 * is listed: the page is already open and the API still decides each request.
 */
export function useVisibleAreas(): readonly AdminArea[] {
  const access = useDerivedAccess();
  return useMemo(
    () =>
      access.known ? ADMIN_AREAS.filter((a) => access.permissions.has(a.permission)) : ADMIN_AREAS,
    [access],
  );
}
