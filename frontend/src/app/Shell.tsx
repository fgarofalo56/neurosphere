import {
  Button,
  Hamburger,
  NavDrawer,
  NavItem as FluentNavItem,
  makeStyles,
  mergeClasses,
  tokens,
} from "@fluentui/react-components";
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactElement,
} from "react";
import { Outlet, useHref, useLinkClickHandler, useLocation } from "react-router";
import {
  LogoSlot,
  NeuroSphereWordmark,
  getThemePack,
  useThemeStore,
  useUiStyle,
} from "../design-system";
import { CopilotDock } from "../features/copilot/CopilotDock";
import { SandboxBanner } from "../features/sandbox/SandboxBanner";
import { DomainSwitcher } from "./DomainSwitcher";
import { ErrorBoundary } from "./ErrorBoundary";
import { UserMenu } from "./UserMenu";
import { useDerivedAccess } from "./derivedAccess";
import { useDomainData, useSelectedDomain } from "./domain";
import { useNavGroupStore } from "./navGroupStore";
import {
  groupNavItems,
  groupOfPath,
  isGroupOpen,
  isNavItemVisible,
  selectedNavTo,
  withDomain,
  type NavItem,
} from "./navigation";

export const PRODUCT_NAME = "NeuroSphere";
export const MAIN_ID = "main-content";

const NAV_WIDTH_OPS = "184px";
const NAV_WIDTH_ENTERPRISE = "248px";
const COMPACT_QUERY = "(max-width: 720px)";

const useStyles = makeStyles({
  root: {
    display: "flex",
    flexDirection: "column",
    minHeight: "100vh",
    backgroundColor: tokens.colorNeutralBackground1,
    color: tokens.colorNeutralForeground1,
  },
  skip: {
    position: "absolute",
    insetInlineStart: tokens.spacingHorizontalM,
    insetBlockStart: "-100px",
    zIndex: 1000,
    paddingBlock: tokens.spacingVerticalS,
    paddingInline: tokens.spacingHorizontalL,
    backgroundColor: tokens.colorNeutralBackground1,
    color: tokens.colorNeutralForeground1,
    border: `${tokens.strokeWidthThick} solid ${tokens.colorStrokeFocus2}`,
    borderRadius: tokens.borderRadiusMedium,
    ":focus": { insetBlockStart: tokens.spacingVerticalM },
  },
  header: {
    display: "flex",
    alignItems: "center",
    flexWrap: "wrap",
    columnGap: tokens.spacingHorizontalM,
    rowGap: tokens.spacingVerticalS,
    paddingBlock: tokens.spacingVerticalS,
    paddingInline: tokens.spacingHorizontalL,
    backgroundColor: tokens.colorNeutralBackground1,
    borderBottom: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
  },
  // Ops console: slim, dark-leaning, instrument-panel header (docs/design/prp-30 mockups).
  headerOps: {
    minHeight: "40px",
    paddingBlock: tokens.spacingVerticalXXS,
    paddingInline: tokens.spacingHorizontalM,
    backgroundColor: tokens.colorNeutralBackground2,
  },
  // Enterprise Fluent: taller, branded top edge, soft elevation.
  headerEnterprise: {
    minHeight: "56px",
    paddingInline: tokens.spacingHorizontalXL,
    borderTop: `3px solid ${tokens.colorBrandBackground}`,
    boxShadow: tokens.shadow4,
    position: "relative",
    zIndex: 1,
  },
  logo: { maxHeight: "32px", maxWidth: "160px" },
  live: {
    display: "inline-flex",
    alignItems: "center",
    columnGap: "6px",
    fontFamily: tokens.fontFamilyMonospace,
    fontSize: "11px",
    color: tokens.colorNeutralForeground2,
    paddingInline: tokens.spacingHorizontalS,
    paddingBlock: "2px",
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    borderRadius: tokens.borderRadiusSmall,
  },
  liveDot: { width: "7px", height: "7px", borderRadius: "50%", flexShrink: 0 },
  spacer: { flexGrow: 1 },
  body: { display: "flex", flexGrow: 1, minHeight: 0 },
  nav: { flexShrink: 0 },
  navOps: { width: NAV_WIDTH_OPS, backgroundColor: tokens.colorNeutralBackground2 },
  navEnterprise: { width: NAV_WIDTH_ENTERPRISE },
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
  main: {
    flexGrow: 1,
    minWidth: 0,
    ":focus": { outlineStyle: "none" },
  },
  mainOps: {
    paddingBlock: "14px",
    paddingInline: "16px",
    backgroundColor: tokens.colorNeutralBackground3,
  },
  mainEnterprise: {
    paddingBlock: tokens.spacingVerticalXXL,
    paddingInline: tokens.spacingHorizontalXXXL,
    // The mockups' canvas: cards (Background1) sit on a Background2 page. Pages use StatusPill
    // rather than brand-tint text, so contrast holds on it (verified by the a11y suite).
    backgroundColor: tokens.colorNeutralBackground2,
  },
});

/** True on narrow viewports, where the drawer becomes an overlay opened by the hamburger. */
function useCompact(): boolean {
  const [compact, setCompact] = useState(() => matches());
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return undefined;
    const query = window.matchMedia(COMPACT_QUERY);
    const onChange = (): void => setCompact(query.matches);
    query.addEventListener("change", onChange);
    onChange();
    return () => query.removeEventListener("change", onChange);
  }, []);
  return compact;
}

function matches(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia(COMPACT_QUERY).matches;
}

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

function ShellNav({
  sections,
  allItems,
  compact,
  navOpen,
  setNavOpen,
}: {
  readonly sections: ReturnType<typeof groupNavItems>;
  readonly allItems: readonly NavItem[];
  readonly compact: boolean;
  readonly navOpen: boolean;
  readonly setNavOpen: (open: boolean) => void;
}): ReactElement {
  const styles = useStyles();
  const { id: styleId } = useUiStyle();
  const ops = styleId === "ops-console";
  const idBase = useId();
  const { pathname } = useLocation();
  const { domainId } = useSelectedDomain();
  const choices = useNavGroupStore((s) => s.choices);
  const setGroupOpen = useNavGroupStore((s) => s.setOpen);
  const selected = selectedNavTo(allItems, pathname);
  const currentGroup = groupOfPath(sections, selected);
  const onNavKeyDown = useNavArrowKeys();
  return (
    <NavDrawer
      aria-label="Primary"
      data-slot="navigation"
      className={
        compact ? undefined : mergeClasses(styles.nav, ops ? styles.navOps : styles.navEnterprise)
      }
      type={compact ? "overlay" : "inline"}
      open={compact ? navOpen : true}
      onOpenChange={(_event, data) => setNavOpen(data.open)}
      // Always set: Fluent fixes controlled or uncontrolled on the first render, when the current
      // page's entry may still be hidden because permissions have not loaded.
      selectedValue={selected ?? ""}
    >
      <div className={styles.navBody} onKeyDown={onNavKeyDown}>
        {sections.map((section, index) => {
          const links = section.items.map((item) => (
            <ShellNavLink
              key={item.to}
              item={item}
              domainId={domainId}
              onNavigate={() => setNavOpen(false)}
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
                    className={mergeClasses(
                      styles.chevron,
                      open ? undefined : styles.chevronClosed,
                    )}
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
    </NavDrawer>
  );
}

const NAV_ARROW_KEYS: readonly string[] = ["ArrowDown", "ArrowUp", "Home", "End"];

/**
 * Arrow-key movement between the group headers and links (ArrowDown and ArrowUp, Home and End). A
 * plain handler on the container, not a Tabster Mover: Tabster injects aria-hidden focus sentinels
 * that axe reports as aria-hidden-focus. Tab order is unchanged; every header and link is a tab stop.
 */
function useNavArrowKeys(): (event: KeyboardEvent<HTMLElement>) => void {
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

/** The active theme pack's header logo beside the mark; nothing at all when the pack ships none. */
function HeaderLogo(): ReactElement | null {
  const styles = useStyles();
  const packId = useThemeStore((s) => s.packId);
  const { asset, altText } = getThemePack(packId).logos.header;
  if (asset === null) return null;
  return (
    <LogoSlot>
      <img src={asset.src} alt={altText} className={styles.logo} />
    </LogoSlot>
  );
}

/**
 * Ops-style "LIVE" label. Static: it carries no freshness figure and fetches nothing, so the
 * request set is identical in every UI style (presentation only).
 */
function LiveIndicator(): ReactElement | null {
  const styles = useStyles();
  const { treatment, health } = useUiStyle();
  if (!treatment.liveIndicator) return null;
  return (
    <span className={styles.live} data-slot="live-indicator">
      <span
        className={styles.liveDot}
        style={{ backgroundColor: health.ok.icon, boxShadow: `0 0 6px 2px ${health.ok.icon}` }}
        aria-hidden="true"
      />
      LIVE
    </span>
  );
}

export interface ShellProps {
  readonly staticItems: readonly NavItem[];
  readonly useNavItems: (() => readonly NavItem[]) | undefined;
}

/**
 * The app shell every route renders inside: skip link, header (product, logo slot, domain
 * switcher, user menu), grouped permission-aware navigation, `main`, and the one CopilotDock.
 */
export function Shell({ staticItems, useNavItems }: ShellProps): ReactElement {
  const styles = useStyles();
  const items = useNavItems === undefined ? staticItems : useNavItems();
  // Navigation hints come from what the server derived for this token, never raw token claims.
  const derived = useDerivedAccess();
  const roles = derived.roles;
  const data = useDomainData();
  const domainPermissions = data?.permissions;
  const accessPermissions = derived.permissions;
  const permissions = useMemo(
    () =>
      domainPermissions === undefined && accessPermissions.size === 0
        ? undefined
        : new Set([...(domainPermissions ?? []), ...accessPermissions]),
    [domainPermissions, accessPermissions],
  );
  const compact = useCompact();
  const [navOpen, setNavOpen] = useState(false);
  const mainRef = useRef<HTMLElement>(null);
  const { id: styleId } = useUiStyle();
  const ops = styleId === "ops-console";
  // The deployment default theme is applied in Providers, before the shell and the sign-in screen.

  // The browser's default 8px body margin would inset the shell; there is no global stylesheet.
  useEffect(() => {
    const previous = document.body.style.margin;
    document.body.style.margin = "0";
    return () => {
      document.body.style.margin = previous;
    };
  }, []);

  const visible = useMemo(() => {
    const held = permissions ?? new Set<string>();
    return items.filter((item) => isNavItemVisible(item, { roles, permissions: held }));
  }, [items, roles, permissions]);
  const sections = useMemo(() => groupNavItems(visible), [visible]);

  return (
    <div className={styles.root}>
      <a
        href={`#${MAIN_ID}`}
        className={styles.skip}
        onClick={(event) => {
          event.preventDefault();
          mainRef.current?.focus();
        }}
      >
        Skip to main content
      </a>
      <header
        className={mergeClasses(styles.header, ops ? styles.headerOps : styles.headerEnterprise)}
      >
        {compact ? (
          <Hamburger aria-label="Open navigation" onClick={() => setNavOpen(true)} />
        ) : null}
        <NeuroSphereWordmark size={ops ? 22 : 28} />
        <HeaderLogo />
        <span className={styles.spacer} />
        <LiveIndicator />
        <DomainSwitcher />
        <UserMenu />
      </header>
      <SandboxBanner />
      <div className={styles.body}>
        <ShellNav
          sections={sections}
          allItems={visible}
          compact={compact}
          navOpen={navOpen}
          setNavOpen={setNavOpen}
        />
        <main
          id={MAIN_ID}
          ref={mainRef}
          tabIndex={-1}
          className={mergeClasses(styles.main, ops ? styles.mainOps : styles.mainEnterprise)}
        >
          <ErrorBoundary>
            <Outlet />
          </ErrorBoundary>
        </main>
      </div>
      {/* Copilot slot: mounted once in the authenticated shell (PRP-19). */}
      <ErrorBoundary>
        <CopilotDock />
      </ErrorBoundary>
    </div>
  );
}
