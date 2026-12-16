import { Button, makeStyles, mergeClasses, tokens } from "@fluentui/react-components";
import type { ReactElement, Ref } from "react";
import { Link, useLocation } from "react-router";
import { NavIcon } from "../../../design-system";
import { withDomain } from "../../navigation";
import type { ShellModel } from "../contract";
import { useNavArrowKeys } from "../shared/AllPagesNav";
import { isTaskCurrent, resolveTasks } from "./tasks";
import { useTaskCounts } from "./useTaskCounts";

const useStyles = makeStyles({
  rail: {
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalXXS,
    boxSizing: "border-box",
    paddingBlock: tokens.spacingVerticalM,
    paddingInline: tokens.spacingHorizontalS,
    backgroundColor: tokens.colorNeutralBackground1,
    borderRight: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    overflowY: "auto",
    "@media (max-width: 720px)": {
      borderRight: "none",
      borderBottom: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    },
  },
  heading: {
    margin: 0,
    paddingBlock: tokens.spacingVerticalS,
    paddingInline: tokens.spacingHorizontalS,
    fontSize: tokens.fontSizeBase200,
    fontWeight: tokens.fontWeightSemibold,
    color: tokens.colorNeutralForeground2,
  },
  list: {
    listStyle: "none",
    margin: 0,
    padding: 0,
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalXXS,
    "@media (max-width: 720px)": { flexDirection: "row", flexWrap: "wrap" },
  },
  task: {
    display: "grid",
    gridTemplateColumns: "32px minmax(0, 1fr) auto",
    columnGap: tokens.spacingHorizontalS,
    alignItems: "center",
    minHeight: "48px",
    boxSizing: "border-box",
    paddingBlock: tokens.spacingVerticalXS,
    paddingInline: tokens.spacingHorizontalS,
    borderRadius: tokens.borderRadiusLarge,
    color: tokens.colorNeutralForeground1,
    textDecorationLine: "none",
    ":hover": { backgroundColor: tokens.colorNeutralBackground1Hover },
    ":focus-visible": {
      outlineStyle: "solid",
      outlineWidth: "2px",
      outlineColor: tokens.colorStrokeFocus2,
      outlineOffset: "-2px",
    },
  },
  current: {
    backgroundColor: tokens.colorBrandBackground2,
    ":hover": { backgroundColor: tokens.colorBrandBackground2Hover },
  },
  icon: {
    gridRow: "1 / 3",
    display: "grid",
    placeItems: "center",
    width: "32px",
    height: "32px",
    borderRadius: tokens.borderRadiusLarge,
    backgroundColor: tokens.colorNeutralBackground3,
    color: tokens.colorNeutralForeground2,
  },
  iconCurrent: {
    backgroundColor: tokens.colorBrandBackground,
    color: tokens.colorNeutralForegroundOnBrand,
  },
  label: { fontWeight: tokens.fontWeightSemibold, fontSize: tokens.fontSizeBase300 },
  description: {
    gridColumn: "2",
    fontSize: tokens.fontSizeBase200,
    color: tokens.colorNeutralForeground2,
    lineHeight: tokens.lineHeightBase200,
  },
  badge: {
    gridRow: "1 / 3",
    gridColumn: "3",
    display: "grid",
    placeItems: "center",
    minWidth: "22px",
    height: "22px",
    boxSizing: "border-box",
    paddingInline: tokens.spacingHorizontalXS,
    borderRadius: tokens.borderRadiusCircular,
    backgroundColor: tokens.colorBrandBackground,
    color: tokens.colorNeutralForegroundOnBrand,
    fontSize: tokens.fontSizeBase200,
    fontWeight: tokens.fontWeightBold,
  },
  visuallyHidden: {
    position: "absolute",
    width: "1px",
    height: "1px",
    overflow: "hidden",
    clipPath: "inset(50%)",
    whiteSpace: "nowrap",
  },
  footer: {
    marginBlockStart: "auto",
    paddingBlockStart: tokens.spacingVerticalS,
    borderTop: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    fontSize: tokens.fontSizeBase200,
    color: tokens.colorNeutralForeground2,
  },
  footerText: { margin: 0, paddingInline: tokens.spacingHorizontalS },
});

export interface TaskRailProps {
  readonly model: ShellModel;
  /** Opens the "Browse all pages" drawer. */
  readonly onBrowseAll: () => void;
  /** The shell keeps this to return focus to the button when the drawer is dismissed. */
  readonly browseRef?: Ref<HTMLButtonElement>;
}

/**
 * The Map layout's task rail and its one "Primary" navigation landmark: five tasks (not pages),
 * each a link to the existing page that does the work, hidden when the navigation model does not
 * list that page. Counts come from existing reads; one that is unavailable is left out, never 0.
 * Arrow keys move between the links with the same plain handler the other shells use.
 */
export function TaskRail({ model, onBrowseAll, browseRef }: TaskRailProps): ReactElement {
  const styles = useStyles();
  const { pathname } = useLocation();
  const onKeyDown = useNavArrowKeys();
  const tasks = resolveTasks(model.items);
  const counts = useTaskCounts(
    model.domainId,
    tasks.map(({ task }) => task.key),
  );
  return (
    <nav aria-label="Primary" data-slot="navigation" className={styles.rail}>
      <p className={styles.heading}>What do you want to do?</p>
      <ul className={styles.list} onKeyDown={onKeyDown}>
        {tasks.map(({ task, item }) => {
          const current = isTaskCurrent(item, pathname);
          const count = counts[task.key];
          return (
            <li key={task.key}>
              <Link
                to={withDomain(item.to, model.domainId)}
                className={mergeClasses(styles.task, current && styles.current)}
                aria-current={current ? "page" : undefined}
                data-task={task.key}
              >
                <span
                  className={mergeClasses(styles.icon, current && styles.iconCurrent)}
                  aria-hidden="true"
                >
                  <NavIcon name={task.icon} size={18} />
                </span>
                <span className={styles.label}>{task.label}</span>
                <span className={styles.description}>{task.description}</span>
                {count === undefined ? null : (
                  <span className={styles.badge} data-slot="task-count">
                    <span aria-hidden="true">{count.text}</span>
                    <span className={styles.visuallyHidden}>{count.words}</span>
                  </span>
                )}
              </Link>
            </li>
          );
        })}
      </ul>
      <div className={styles.footer}>
        <p className={styles.footerText}>Looking for a specific page?</p>
        <Button ref={browseRef} appearance="transparent" size="small" onClick={onBrowseAll}>
          Browse all pages
        </Button>
      </div>
    </nav>
  );
}
