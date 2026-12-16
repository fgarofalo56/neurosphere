import {
  Button,
  NavItem as FluentNavItem,
  makeStyles,
  mergeClasses,
  tokens,
} from "@fluentui/react-components";
import { useCallback, useId, type KeyboardEvent, type ReactElement } from "react";
import { useHref, useLinkClickHandler } from "react-router";
import { useUiStyle } from "../../../design-system";
import { useNavGroupStore } from "../../navGroupStore";
import { isGroupOpen, withDomain, type NavItem, type NavSection } from "../../navigation";
import type { ShellModel } from "../contract";

// Moved unchanged from Shell.tsx (PRP-140 grouped collapsible list); PRP-142 clarification 6.
const useStyles = makeStyles({
  itemOps: { minHeight: "28px", fontSize: tokens.fontSizeBase200 },
  itemEnterprise: { minHeight: "36px" },
  sectionOps: {
    fontSize: "10px",
    textTransform: "uppercase",
    letterSpacing: "0.1em",
  },
  // Plain container, not NavDrawerBody: its tabster Mover injects aria-hidden focus sentinels on
  // every page, which axe reports as aria-hidden-focus.
  navBody: {
    display: "flex",
    flexDirection: "column",
    paddingBlock: tokens.spacingVerticalS,
    overflowY: "auto",
  },
  group: { display: "flex", flexDirection: "column" },
  // Disclosure header: a plain button (not a heading) so it adds nothing to the page outline.
  groupHeader: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    columnGap: tokens.spacingHorizontalXS,
    boxSizing: "border-box",
    width: "100%",
    minWidth: "0",
    maxWidth: "none",
    minHeight: "28px",
    marginBlock: "0",
    paddingBlock: tokens.spacingVerticalXS,
    paddingInline: tokens.spacingHorizontalMNudge, // lines up with the links below
    borderRadius: tokens.borderRadiusMedium,
    backgroundColor: "transparent",
    color: tokens.colorNeutralForeground2,
    fontFamily: tokens.fontFamilyBase,
    fontSize: tokens.fontSizeBase200,
    fontWeight: tokens.fontWeightSemibold,
    textAlign: "start",
    cursor: "pointer",
    ":focus-visible": {
      outlineStyle: "solid",
      outlineWidth: "2px",
      outlineColor: tokens.colorStrokeFocus2,
      outlineOffset: "-2px",
    },
  },
  groupHeaderHover: {
    ":hover": {
      backgroundColor: tokens.colorNeutralBackground2Hover,
      color: tokens.colorNeutralForeground2Hover,
    },
  },
  // The header of the current page's group does nothing: no hover or pressed look, and not greyed.
  groupHeaderCurrent: {
    cursor: "default",
    ":hover": {
      backgroundColor: "transparent",
      color: tokens.colorNeutralForeground2,
    },
    ":hover:active": {
      backgroundColor: "transparent",
      color: tokens.colorNeutralForeground2,
    },
  },
  groupHeaderEnterprise: {
    minHeight: "36px",
    fontSize: tokens.fontSizeBase300,
  },
  groupLabel: { minWidth: 0, overflowWrap: "anywhere" },
  chevron: { flexShrink: 0, width: "12px", height: "12px" },
  chevronClosed: { transform: "rotate(-90deg)" },
  groupList: { display: "flex", flexDirection: "column" },
});

/** A real anchor (open in new tab, copy link) that navigates client-side on a plain click. */
function ShellNavLink({
  item,
  domainId,
  onNavigate,
}: {
  readonly item: NavItem;
  readonly domainId: string;
  readonly onNavigate: () => void;
}): ReactElement {
  const styles = useStyles();
  const { id: styleId } = useUiStyle();
  const to = withDomain(item.to, domainId);
  const href = useHref(to);
  const handleClick = useLinkClickHandler(to);
  return (
    <FluentNavItem
      as="a"
      href={href}
      value={item.to}
      className={styleId === "ops-console" ? styles.itemOps : styles.itemEnterprise}
      onClick={(event) => {
        handleClick(event);
        onNavigate();
      }}
    >
      {item.label}
    </FluentNavItem>
  );
}

const NAV_ARROW_KEYS: readonly string[] = ["ArrowDown", "ArrowUp", "Home", "End"];

/**
 * Arrow-key movement between the group headers and links (ArrowDown and ArrowUp, Home and End). A
 * plain handler on the container, not a Tabster Mover: Tabster injects aria-hidden focus sentinels
 * that axe reports as aria-hidden-focus. Tab order is unchanged; every header and link is a tab stop.
 */
export function useNavArrowKeys(): (event: KeyboardEvent<HTMLElement>) => void {
  return useCallback((event: KeyboardEvent<HTMLElement>): void => {
    const pressed = event.key;
    if (!NAV_ARROW_KEYS.includes(pressed) || event.altKey || event.ctrlKey || event.metaKey) return;
    const links = Array.from(
      event.currentTarget.querySelectorAll<HTMLElement>("a[href], button[data-nav-group]"),
    );
    const current = links.indexOf(document.activeElement as HTMLElement);
    if (links.length === 0 || current === -1) return;
    const last = links.length - 1;
    const next =
      pressed === "Home"
        ? 0
        : pressed === "End"
          ? last
          : pressed === "ArrowDown"
            ? Math.min(current + 1, last)
            : Math.max(current - 1, 0);
    event.preventDefault();
    links[next]?.focus();
  }, []);
}

export interface AllPagesNavProps {
  readonly model: ShellModel;
  /**
   * Sections to list; defaults to every visible section of the model. A layout may pass a subset
   * of `model.sections` (for example one group), never entries of its own.
   */
  readonly sections?: readonly NavSection[];
  /** Called after a link is followed (close an overlay, a sheet or a drawer). */
  readonly onNavigate: () => void;
}

/**
 * The grouped, collapsible list of every visible page (PRP-140): disclosure buttons per group,
 * Fluent `NavItem` links carrying `?domain_id=`, arrow-key movement. It renders inside a Fluent
 * `NavDrawer` or `Nav` (which provides the selected value) that the layout supplies, together
 * with the "Primary" landmark name.
 */
export function AllPagesNav({ model, sections, onNavigate }: AllPagesNavProps): ReactElement {
  const styles = useStyles();
  const { id: styleId } = useUiStyle();
  const ops = styleId === "ops-console";
  const idBase = useId();
  const choices = useNavGroupStore((s) => s.choices);
  const setGroupOpen = useNavGroupStore((s) => s.setOpen);
  const currentGroup = model.currentGroup;
  const onNavKeyDown = useNavArrowKeys();
  const shown = sections ?? model.sections;
  return (
    <div className={styles.navBody} onKeyDown={onNavKeyDown}>
      {shown.map((section, index) => {
        const links = section.items.map((item) => (
          <ShellNavLink
            key={item.to}
            item={item}
            domainId={model.domainId}
            onNavigate={onNavigate}
          />
        ));
        const group = section.group;
        if (group === undefined) return <div key="ungrouped">{links}</div>;
        const headerId = `${idBase}-h${index}`;
        const listId = `${idBase}-l${index}`;
        const open = isGroupOpen(group, { stored: choices[group], currentGroup });
        const current = currentGroup === group;
        return (
          <div key={group} role="group" aria-labelledby={headerId} className={styles.group}>
            {/* A button, not a heading: the group name adds nothing to the page outline. */}
            <Button
              appearance="transparent"
              iconPosition="after"
              icon={
                <svg
                  aria-hidden="true"
                  focusable="false"
                  viewBox="0 0 12 12"
                  className={mergeClasses(styles.chevron, open ? undefined : styles.chevronClosed)}
                >
                  <path
                    d="M2 4l4 4 4-4"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.5"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              }
              id={headerId}
              data-nav-group={group}
              aria-expanded={open}
              aria-controls={open ? listId : undefined}
              aria-disabled={current ? true : undefined}
              className={mergeClasses(
                styles.groupHeader,
                ops ? styles.sectionOps : styles.groupHeaderEnterprise,
                current ? styles.groupHeaderCurrent : styles.groupHeaderHover,
              )}
              onClick={() => {
                if (current) return;
                setGroupOpen(group, !open);
              }}
            >
              <span className={styles.groupLabel}>{group}</span>
            </Button>
            {open ? (
              <div id={listId} className={styles.groupList}>
                {links}
              </div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
