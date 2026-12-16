import { Button, Popover, PopoverSurface, PopoverTrigger } from "@fluentui/react-components";
import type { ReactElement, ReactNode } from "react";

/**
 * PRP-142 placeholder created by item 1 so the barrel never changes; item 2 owns this file.
 * Caveats that must stay on a page live here, opened by a labelled button, not as paragraphs at
 * the top of the page.
 */
export interface HelpPopoverProps {
  /** Accessible name of the trigger, for example "About this page". */
  readonly label: string;
  readonly children: ReactNode;
}

export function HelpPopover({ label, children }: HelpPopoverProps): ReactElement {
  return (
    <Popover withArrow>
      <PopoverTrigger disableButtonEnhancement>
        <Button appearance="subtle" size="small" aria-label={label}>
          ?
        </Button>
      </PopoverTrigger>
      <PopoverSurface aria-label={label}>{children}</PopoverSurface>
    </Popover>
  );
}
