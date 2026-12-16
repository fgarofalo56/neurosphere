import { Button, Popover, PopoverSurface, makeStyles } from "@fluentui/react-components";
import { useRef, useState, type ReactElement, type ReactNode } from "react";

/**
 * Caveats that must stay on a page live here, opened by a labelled button, not as paragraphs at
 * the top of the page (PRP-142: one sentence of at most 160 characters between the `h1` and the
 * content).
 */
export interface HelpPopoverProps {
  /** Accessible name of the trigger, for example "About this page". */
  readonly label: string;
  readonly children: ReactNode;
}

const useStyles = makeStyles({
  trigger: { minWidth: "24px", minHeight: "24px" },
  surface: { maxWidth: "360px", overflowWrap: "anywhere" },
});

function HelpGlyph(): ReactElement {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <circle cx="8" cy="8" r="6.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path
        d="M6.2 6.3a1.9 1.9 0 013.7.6c0 1.2-1.9 1.5-1.9 2.7M8 11.7v.1"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function HelpPopover({ label, children }: HelpPopoverProps): ReactElement {
  const styles = useStyles();
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  // The Popover is mounted only while it is open. A mounted Fluent Popover registers a Tabster
  // root, which puts two focusable, aria-hidden sentinels on the body of every page that has a
  // help button (axe: aria-hidden-focus). Closed, this is a plain button.
  return (
    <>
      <Button
        ref={triggerRef}
        appearance="subtle"
        size="small"
        className={styles.trigger}
        aria-label={label}
        aria-haspopup="dialog"
        aria-expanded={open}
        title={label}
        icon={<HelpGlyph />}
        onClick={() => setOpen((value) => !value)}
        onKeyDown={(event) => {
          if (event.key === "Escape" && open) {
            event.stopPropagation();
            setOpen(false);
          }
        }}
      />
      {open ? (
        <Popover
          withArrow
          open
          positioning={{ target: triggerRef.current }}
          onOpenChange={(event, data) => {
            if (data.open) return;
            // A click on the trigger is handled by the trigger itself (it toggles).
            const target = event.target;
            if (target instanceof Node && triggerRef.current?.contains(target)) return;
            setOpen(false);
            triggerRef.current?.focus();
          }}
        >
          <PopoverSurface aria-label={label} className={styles.surface}>
            {children}
          </PopoverSurface>
        </Popover>
      ) : null}
    </>
  );
}
