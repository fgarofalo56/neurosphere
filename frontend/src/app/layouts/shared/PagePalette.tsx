import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
  Input,
  makeStyles,
  mergeClasses,
  tokens,
} from "@fluentui/react-components";
import { useId, useMemo, useState, type KeyboardEvent, type ReactElement } from "react";
import { useNavigate } from "react-router";
import { withDomain, type NavItem } from "../../navigation";
import type { ShellModel } from "../contract";

/** Most results the palette lists at once. */
export const PALETTE_LIMIT = 12;

/**
 * Pages whose label (or group) matches `query`, best first: label starts with the query, then a
 * word of the label starts with it, then the label or group contains it. Searches only `items`,
 * which is the model's already-visible list, so a hidden page is never offered. An empty query
 * lists the first `limit` pages in model order.
 */
export function searchPages(
  items: readonly NavItem[],
  query: string,
  limit: number = PALETTE_LIMIT,
): NavItem[] {
  const q = query.trim().toLowerCase();
  if (q === "") return items.slice(0, limit);
  const scored: { item: NavItem; score: number; index: number }[] = [];
  items.forEach((item, index) => {
    const label = item.label.toLowerCase();
    const group = (item.group ?? "").toLowerCase();
    let score = 0;
    if (label.startsWith(q)) score = 3;
    else if (label.split(/[\s&/-]+/).some((w) => w.startsWith(q))) score = 2;
    else if (label.includes(q) || group.includes(q)) score = 1;
    if (score > 0) scored.push({ item, score, index });
  });
  scored.sort((a, b) => b.score - a.score || a.index - b.index);
  return scored.slice(0, limit).map((s) => s.item);
}

const useStyles = makeStyles({
  list: {
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalXXS,
    marginBlockStart: tokens.spacingVerticalS,
    maxHeight: "50vh",
    overflowY: "auto",
  },
  option: {
    display: "flex",
    justifyContent: "space-between",
    columnGap: tokens.spacingHorizontalM,
    minHeight: "32px",
    alignItems: "center",
    paddingInline: tokens.spacingHorizontalS,
    borderRadius: tokens.borderRadiusMedium,
    cursor: "pointer",
  },
  active: {
    backgroundColor: tokens.colorNeutralBackground1Selected,
    outline: `${tokens.strokeWidthThick} solid ${tokens.colorStrokeFocus2}`,
  },
  group: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200 },
  empty: { color: tokens.colorNeutralForeground2 },
});

export interface PagePaletteProps {
  readonly model: ShellModel;
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
}

/**
 * "Go to page": a modal Fluent dialog with a combobox field over a listbox of visible pages
 * (WAI-ARIA combobox pattern). Arrow keys move the active option, Enter opens it, Escape closes
 * the dialog and Fluent returns focus to the opener. The layout decides how it is opened
 * (Ctrl K, a search field); the palette itself registers no global shortcut.
 */
export function PagePalette({ model, open, onOpenChange }: PagePaletteProps): ReactElement {
  const styles = useStyles();
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const listId = useId();
  const optionId = useId();
  const results = useMemo(() => searchPages(model.items, query), [model.items, query]);
  const current = Math.min(active, Math.max(results.length - 1, 0));

  const close = (): void => {
    setQuery("");
    setActive(0);
    onOpenChange(false);
  };
  const go = (item: NavItem): void => {
    close();
    void navigate(withDomain(item.to, model.domainId));
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>): void => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (results.length === 0) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive((current + step + results.length) % results.length);
    } else if (event.key === "Enter") {
      const chosen = results[current];
      if (chosen === undefined) return;
      event.preventDefault();
      go(chosen);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(_event, data) => {
        if (data.open) onOpenChange(true);
        else close();
      }}
    >
      <DialogSurface>
        <DialogBody>
          <DialogTitle>Go to page</DialogTitle>
          <DialogContent>
            <Input
              role="combobox"
              aria-label="Page name"
              aria-expanded={results.length > 0}
              aria-controls={listId}
              aria-autocomplete="list"
              aria-activedescendant={
                results.length > 0 ? `${optionId}-${current.toString()}` : undefined
              }
              value={query}
              onChange={(_event, data) => {
                setQuery(data.value);
                setActive(0);
              }}
              onKeyDown={onKeyDown}
            />
            <div id={listId} role="listbox" aria-label="Pages" className={styles.list}>
              {results.map((item, index) => (
                <div
                  key={item.to}
                  id={`${optionId}-${index.toString()}`}
                  role="option"
                  aria-selected={index === current}
                  className={mergeClasses(styles.option, index === current && styles.active)}
                  onClick={() => go(item)}
                >
                  <span>{item.label}</span>
                  {item.group === undefined ? null : (
                    <span className={styles.group}>{item.group}</span>
                  )}
                </div>
              ))}
            </div>
            {results.length === 0 ? (
              <p className={styles.empty} role="status">
                No page matches.
              </p>
            ) : null}
          </DialogContent>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}
