import { Button, makeStyles, tokens } from "@fluentui/react-components";
import { useCallback, useEffect, useRef, useState, type ReactElement } from "react";
import { NavIcon } from "../../../design-system";
import type { ShellModel } from "../contract";
import { PagePalette } from "../shared/PagePalette";

const useStyles = makeStyles({
  field: {
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "flex-start",
    columnGap: tokens.spacingHorizontalS,
    minWidth: "200px",
    flexGrow: 1,
    maxWidth: "420px",
    minHeight: "28px",
    color: tokens.colorNeutralForeground2,
    backgroundColor: tokens.colorNeutralBackground1,
    fontWeight: tokens.fontWeightRegular,
  },
  label: { flexGrow: 1, textAlign: "start" },
  keys: {
    fontFamily: tokens.fontFamilyMonospace,
    fontSize: tokens.fontSizeBase100,
    paddingInline: tokens.spacingHorizontalXS,
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke1}`,
    borderRadius: tokens.borderRadiusSmall,
  },
});

/** True for Ctrl K or Cmd K (no other modifier). */
export function isPaletteShortcut(event: KeyboardEvent): boolean {
  return (
    (event.ctrlKey || event.metaKey) &&
    !event.altKey &&
    !event.shiftKey &&
    event.key.toLowerCase() === "k"
  );
}

/**
 * The header search field and the Ctrl K shortcut. Both open the shared `PagePalette`, which lists
 * only the model's visible pages. When the palette closes, focus returns to the element that had
 * it when it opened (the field, or whatever held focus when Ctrl K was pressed).
 */
export function ConsolePalette({ model }: { readonly model: ShellModel }): ReactElement {
  const styles = useStyles();
  const [open, setOpen] = useState(false);
  const returnTo = useRef<HTMLElement | null>(null);
  const field = useRef<HTMLButtonElement | null>(null);

  const openPalette = useCallback((): void => {
    const active = document.activeElement;
    returnTo.current =
      active instanceof HTMLElement && active !== document.body ? active : field.current;
    setOpen(true);
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent): void => {
      if (!isPaletteShortcut(event)) return;
      event.preventDefault();
      openPalette();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [openPalette]);

  const onOpenChange = (next: boolean): void => {
    setOpen(next);
    if (next) return;
    const target = returnTo.current ?? field.current;
    // After Fluent has unmounted the dialog surface and released its focus trap.
    window.setTimeout(() => target?.focus(), 0);
  };

  return (
    <>
      <Button
        ref={field}
        appearance="outline"
        size="small"
        className={styles.field}
        icon={<NavIcon name="search" size={16} />}
        aria-haspopup="dialog"
        aria-keyshortcuts="Control+K"
        data-slot="console-palette-field"
        onClick={openPalette}
      >
        <span className={styles.label}>Search pages</span>
        {/* No aria-label: the name is the visible text, so it always contains the visible label. */}
        <span className={styles.keys}>Ctrl K</span>
      </Button>
      <PagePalette model={model} open={open} onOpenChange={onOpenChange} />
    </>
  );
}
