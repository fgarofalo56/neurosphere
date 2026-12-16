import { makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { NavIcon } from "../../../design-system";
import { CopilotDock } from "../../../features/copilot/CopilotDock";
import { ErrorBoundary } from "../../ErrorBoundary";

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
  host: {
    position: "relative",
    flexGrow: 1,
    minHeight: "200px",
    transform: "translateZ(0)",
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
