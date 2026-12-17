import {
  Button,
  Menu,
  MenuDivider,
  MenuGroup,
  MenuGroupHeader,
  MenuItem,
  MenuItemRadio,
  MenuList,
  MenuPopover,
  MenuTrigger,
  makeStyles,
} from "@fluentui/react-components";
import type { ReactElement } from "react";
import { signOut, useRoles } from "../auth";
import {
  THEME_NAMES,
  THEME_PACKS,
  UI_LAYOUTS,
  isLayoutId,
  isThemeName,
  isThemePackId,
  useThemeStore,
  type ThemeName,
} from "../design-system";
import { SandboxToggle } from "../features/sandbox/SandboxToggle";
import { useDomainData } from "./domain";

const useStyles = makeStyles({
  accountLabel: {
    display: "block",
    maxWidth: "14rem",
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  },
});

const MODE_LABELS: Readonly<Record<ThemeName, string>> = {
  light: "Light",
  dark: "Dark",
  "high-contrast": "High contrast",
};

/**
 * Shows the display role(s), the layout, theme mode and pack pickers and the sandbox switch, and
 * offers sign out (which also clears the remembered domain). The "Layout" group lists every
 * selectable layout (Console, Briefing, Map). Layout, theme and sandbox choices are UI
 * preferences only; they never change what the API allows.
 */
export function UserMenu(): ReactElement {
  const { label } = useRoles();
  const data = useDomainData();
  const themeName = useThemeStore((s) => s.themeName);
  const packId = useThemeStore((s) => s.packId);
  const setTheme = useThemeStore((s) => s.setTheme);
  const setPack = useThemeStore((s) => s.setPack);
  const layoutId = useThemeStore((s) => s.layoutId);
  const setLayout = useThemeStore((s) => s.setLayout);
  const layoutIds = useThemeStore((s) => s.selectableLayoutIds);
  const styles = useStyles();
  return (
    <>
      <SandboxToggle />
      <Menu
        checkedValues={{
          mode: [themeName],
          pack: [packId],
          layout: [layoutId],
        }}
        onCheckedValueChange={(_event, { name, checkedItems }) => {
          const value = checkedItems[0];
          if (name === "layout" && isLayoutId(value)) setLayout(value);
          if (name === "mode" && isThemeName(value)) setTheme(value);
          if (name === "pack" && isThemePackId(value)) setPack(value);
        }}
      >
        <MenuTrigger disableButtonEnhancement>
          <Button appearance="subtle" title={`Account: ${label}`}>
            {/* Someone with every role has a long label: it is cut with an ellipsis, so the
                header keeps its place. The full text stays the button's name and its tooltip. */}
            <span className={styles.accountLabel}>{`Account: ${label}`}</span>
          </Button>
        </MenuTrigger>
        <MenuPopover>
          <MenuList>
            <MenuGroup>
              <MenuGroupHeader>Layout</MenuGroupHeader>
              {layoutIds.map((id) => (
                <MenuItemRadio key={id} name="layout" value={id}>
                  {UI_LAYOUTS[id].displayName}
                </MenuItemRadio>
              ))}
            </MenuGroup>
            <MenuDivider />
            <MenuGroup>
              <MenuGroupHeader>Theme mode</MenuGroupHeader>
              {THEME_NAMES.map((name) => (
                <MenuItemRadio key={name} name="mode" value={name}>
                  {MODE_LABELS[name]}
                </MenuItemRadio>
              ))}
            </MenuGroup>
            <MenuDivider />
            <MenuGroup>
              <MenuGroupHeader>Theme pack</MenuGroupHeader>
              {Object.values(THEME_PACKS).map((pack) => (
                <MenuItemRadio key={pack.id} name="pack" value={pack.id}>
                  {pack.displayName}
                </MenuItemRadio>
              ))}
            </MenuGroup>
            <MenuDivider />
            <MenuItem
              onClick={() => {
                data?.forget();
                void signOut();
              }}
            >
              Sign out
            </MenuItem>
          </MenuList>
        </MenuPopover>
      </Menu>
    </>
  );
}
