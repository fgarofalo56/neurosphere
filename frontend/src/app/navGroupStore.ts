import { create } from "zustand";
import { persist } from "zustand/middleware";
import { NAV_GROUPS, type NavGroup } from "./navigation";

export const NAV_GROUP_STORAGE_KEY = "ns.nav-groups";

export type NavGroupChoices = Partial<Record<NavGroup, boolean>>;

export interface NavGroupState {
  /** The user's explicit open (true) or closed (false) choices; never the derived current-page opening. */
  readonly choices: NavGroupChoices;
  readonly setOpen: (group: NavGroup, open: boolean) => void;
}

/** Keeps known group names with boolean values; anything else (wrong shape included) gives `{}`. */
function sanitizeChoices(value: unknown): NavGroupChoices {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return {};
  const record = value as Record<string, unknown>;
  const out: NavGroupChoices = {};
  for (const group of NAV_GROUPS) {
    const choice = record[group];
    if (typeof choice === "boolean") out[group] = choice;
  }
  return out;
}

/**
 * UI preference only (persisted to localStorage, per browser, no identifier). Nothing is written
 * until the user toggles a group.
 */
export const useNavGroupStore = create<NavGroupState>()(
  persist(
    (set) => ({
      choices: {},
      setOpen: (group, open) => {
        set((s) => ({ choices: { ...s.choices, [group]: open } }));
      },
    }),
    {
      name: NAV_GROUP_STORAGE_KEY,
      partialize: (s) => ({ choices: s.choices }),
      merge: (persisted, current) => ({
        ...current,
        choices: sanitizeChoices((persisted as { choices?: unknown } | null | undefined)?.choices),
      }),
    },
  ),
);
