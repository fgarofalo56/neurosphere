import {
  Button,
  Nav,
  Tooltip,
  makeStyles,
  mergeClasses,
  shorthands,
  tokens,
} from "@fluentui/react-components";
import { useEffect, useState, type KeyboardEvent, type ReactElement } from "react";
import { NavIcon } from "../../../design-system";
import { useNavGroupStore } from "../../navGroupStore";
import { isGroupOpen, type NavGroup, type NavSection } from "../../navigation";
import type { LayoutShellProps } from "../contract";
import { AllPagesNav } from "../shared/AllPagesNav";
import { navGroupIcon } from "../shared/navIcons";

/** Name of the rail entry for entries that carry no group. */
const UNGROUPED_LABEL = "Pages";
const RAIL_KEYS: readonly string[] = ["ArrowDown", "ArrowUp", "Home", "End"];

const useStyles = makeStyles({
  nav: {
    display: "flex",
    flexDirection: "row",
    flexShrink: 0,
    minHeight: 0,
    backgroundColor: tokens.colorNeutralBackground2,
    ...shorthands.borderRight(tokens.strokeWidthThin, "solid", tokens.colorNeutralStroke2),
  },
  rail: {
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    rowGap: tokens.spacingVerticalXS,
    paddingBlock: tokens.spacingVerticalS,
    paddingInline: tokens.spacingHorizontalXS,
    width: "48px",
    boxSizing: "border-box",
    ...shorthands.borderRight(tokens.strokeWidthThin, "solid", tokens.colorNeutralStroke2),
  },
  railButton: {
    minWidth: "36px",
    minHeight: "36px",
    color: tokens.colorNeutralForeground2,
  },
  railButtonActive: {
    color: tokens.colorNeutralForeground1,
    backgroundColor: tokens.colorBrandBackground2,
    boxShadow: `inset 2px 0 0 ${tokens.colorBrandForeground1}`,
  },
  list: { width: "200px", overflowY: "auto", minWidth: 0 },
  areaTitle: {
    margin: 0,
    paddingInline: tokens.spacingHorizontalM,
    paddingBlockStart: tokens.spacingVerticalM,
    fontSize: tokens.fontSizeBase300,
    fontWeight: tokens.fontWeightSemibold,
    color: tokens.colorNeutralForeground1,
  },
});

function areaName(section: NavSection): string {
  return section.group ?? UNGROUPED_LABEL;
}

export interface ConsoleNavProps extends LayoutShellProps {
  /** Called after a page link is followed (closes the narrow-screen overlay). */
  readonly onNavigate: () => void;
}

/**
 * The Console navigation: an icon rail with one button per area (navigation group with a visible
 * entry) and, beside it, the page list of the CURRENT area only. Both come from the shell model's
 * sections as given; nothing is filtered here. The whole block is the one "Primary" landmark.
 * Arrow keys move between rail icons (a roving tab stop, no Tabster).
 */
export function ConsoleNav({ model, onNavigate }: ConsoleNavProps): ReactElement {
  const styles = useStyles();
  const setGroupOpen = useNavGroupStore((s) => s.setOpen);
  const [chosen, setChosen] = useState<string | undefined>(undefined);
  const sections = model.sections;
  // Following a link (or any route change) puts the list back on the page's own area.
  useEffect(() => {
    setChosen(undefined);
  }, [model.currentGroup]);

  const names = sections.map(areaName);
  const fallback = model.currentGroup ?? names[0];
  const activeName = chosen !== undefined && names.includes(chosen) ? chosen : fallback;
  const active = sections.find((s) => areaName(s) === activeName);

  const onRailKeyDown = (event: KeyboardEvent<HTMLElement>): void => {
    if (!RAIL_KEYS.includes(event.key) || event.altKey || event.ctrlKey || event.metaKey) return;
    const buttons = Array.from(
      event.currentTarget.querySelectorAll<HTMLElement>("button[data-rail-area]"),
    );
    const current = buttons.indexOf(document.activeElement as HTMLElement);
    if (buttons.length === 0 || current === -1) return;
    const last = buttons.length - 1;
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? last
          : event.key === "ArrowDown"
            ? Math.min(current + 1, last)
            : Math.max(current - 1, 0);
    event.preventDefault();
    buttons[next]?.focus();
  };

  const choose = (section: NavSection): void => {
    setChosen(areaName(section));
    // The page list shows one area: open its group so its pages are not behind a collapsed header.
    // Plain navigation within the current or an already open group writes nothing.
    if (section.group === undefined || section.group === model.currentGroup) return;
    const group = section.group as NavGroup;
    const open = isGroupOpen(group, {
      stored: useNavGroupStore.getState().choices[group],
      currentGroup: model.currentGroup,
    });
    if (!open) setGroupOpen(group, true);
  };

  return (
    // Fluent Nav is a plain div: the landmark role and name are set here (as NavDrawer does).
    <Nav
      role="navigation"
      aria-label="Primary"
      data-slot="navigation"
      className={styles.nav}
      // Always set: Fluent fixes controlled or uncontrolled on the first render.
      selectedValue={model.selectedTo ?? ""}
    >
      <div className={styles.rail} role="group" aria-label="Areas" onKeyDown={onRailKeyDown}>
        {sections.map((section) => {
          const name = areaName(section);
          const isActive = name === activeName;
          return (
            <Tooltip key={name} content={name} relationship="label" positioning="after">
              <Button
                appearance="subtle"
                className={mergeClasses(styles.railButton, isActive && styles.railButtonActive)}
                icon={<NavIcon name={navGroupIcon(section.group)} />}
                aria-pressed={isActive}
                tabIndex={isActive ? 0 : -1}
                data-rail-area={name}
                onClick={() => choose(section)}
              />
            </Tooltip>
          );
        })}
      </div>
      <div className={styles.list} data-slot="console-page-list">
        {active === undefined ? null : (
          <AllPagesNav model={model} sections={[active]} onNavigate={onNavigate} />
        )}
      </div>
    </Nav>
  );
}
