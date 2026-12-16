import {
  Button,
  DrawerBody,
  DrawerHeader,
  DrawerHeaderTitle,
  Nav,
  OverlayDrawer,
} from "@fluentui/react-components";
import type { ReactElement } from "react";
import type { ShellModel } from "../contract";
import { AllPagesNav } from "../shared/AllPagesNav";

export interface AllPagesDrawerProps {
  readonly model: ShellModel;
  readonly open: boolean;
  /**
   * Called when the drawer should close. `dismissed` is true for Escape, the Close button and a
   * click outside (focus belongs back on the opener) and false after a page link was followed
   * (the new page takes focus).
   */
  readonly onClose: (dismissed: boolean) => void;
}

/**
 * "Browse all pages": the shared grouped list (`AllPagesNav`, PRP-140) in a modal drawer. Fluent
 * traps focus inside and Escape closes it; the shell returns focus to the button that opened it.
 * Choosing a link closes it. The drawer is a dialog, not a second navigation landmark: the rail
 * is the one "Primary" landmark. It lists exactly the model's visible entries.
 */
export function AllPagesDrawer({ model, open, onClose }: AllPagesDrawerProps): ReactElement {
  return (
    <OverlayDrawer
      open={open}
      position="start"
      size="small"
      aria-label="All pages"
      onOpenChange={(_event, data) => {
        if (!data.open) onClose(true);
      }}
    >
      <DrawerHeader>
        <DrawerHeaderTitle
          action={
            <Button appearance="subtle" onClick={() => onClose(true)}>
              Close
            </Button>
          }
        >
          All pages
        </DrawerHeaderTitle>
      </DrawerHeader>
      <DrawerBody>
        {/* A Fluent Nav is a plain div here: the AllPagesNav links need its selected value. */}
        <Nav selectedValue={model.selectedTo ?? ""}>
          <AllPagesNav model={model} onNavigate={() => onClose(false)} />
        </Nav>
      </DrawerBody>
    </OverlayDrawer>
  );
}
