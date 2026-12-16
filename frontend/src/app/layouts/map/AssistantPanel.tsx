import { makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { NavIcon } from "../../../design-system";
import { CopilotDock } from "../../../features/copilot/CopilotDock";
import { ErrorBoundary } from "../../ErrorBoundary";

/** Height of the Map header (its `minHeight`); the assistant host sticks right under it. */
export const HEADER_HEIGHT = "52px";

const useStyles = makeStyles({
  panel: {
    display: "flex",
    flexDirection: "column",
    minHeight: 0,
    minWidth: 0,
    boxSizing: "border-box",
    backgroundColor: tokens.colorNeutralBackground1,
    borderLeft: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    "@media (max-width: 720px)": {
      borderLeft: "none",
      borderTop: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
      minHeight: "240px",
    },
  },
  head: {
    display: "flex",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalS,
    paddingBlock: tokens.spacingVerticalM,
    paddingInline: tokens.spacingHorizontalL,
    color: tokens.colorBrandForeground1,
  },
  title: {
    margin: 0,
    fontSize: tokens.fontSizeBase400,
    fontWeight: tokens.fontWeightSemibold,
    color: tokens.colorNeutralForeground1,
  },
  note: {
    marginInlineStart: "auto",
    fontSize: tokens.fontSizeBase200,
    color: tokens.colorNeutralForeground2,
  },
  intro: {
    margin: 0,
    paddingInline: tokens.spacingHorizontalL,
    color: tokens.colorNeutralForeground2,
    fontSize: tokens.fontSizeBase300,
  },
  // `transform` makes this box the containing block of the dock's fixed toggle and panel, so the
  // assistant opens inside the side column instead of floating over the viewport. The dock is
  // unchanged: the same component, the same not-configured state, the same one instance.
  // `position: sticky` keeps the host (and with it the dock's toggle) in the viewport when the
  // column is stretched to a tall page: it is the viewport minus the header high and sticks under it.
  host: {
    position: "sticky",
    top: HEADER_HEIGHT,
    height: `calc(100vh - ${HEADER_HEIGHT})`,
    minHeight: "200px",
    transform: "translateZ(0)",
    "@media (max-width: 720px)": {
      position: "relative",
      top: "auto",
      height: "auto",
      flexGrow: 1,
    },
  },
});

/**
 * The assistant side panel of the Map layout. It hosts the existing `CopilotDock` (the one
 * instance of the contract), so the chat, its context chip and its designed "not configured"
 * state when the copilot is off are exactly the dock's own. The panel adds no request: the dock
 * asks for its status only when it is opened.
 */
export function AssistantPanel(): ReactElement {
  const styles = useStyles();
  return (
    <aside aria-label="Assistant" className={styles.panel} data-slot="assistant-panel">
      <div className={styles.head}>
        <NavIcon name="assistant" size={18} />
        <p className={styles.title}>Assistant</p>
        <span className={styles.note}>Answers from your estate only</span>
      </div>
      <p className={styles.intro}>Ask about agents, owners, models, cost and policies.</p>
      <div className={styles.host}>
        <ErrorBoundary>
          <CopilotDock />
        </ErrorBoundary>
      </div>
    </aside>
  );
}
