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
} from "@fluentui/react-components";
import type { ReactElement } from "react";
import { signOut, useRoles } from "../auth";
import {
  THEME_NAMES,
  THEME_PACKS,
  UI_LAYOUTS,
  UI_STYLES,
  UI_STYLE_IDS,
  isLayoutId,
  isThemeName,
  isThemePackId,
  isUiStyleId,
  useThemeStore,
  type LayoutId,
  type ThemeName,
} from "../design-system";
import { SandboxToggle } from "../features/sandbox/SandboxToggle";
import { useDomainData } from "./domain";

const MODE_LABELS: Readonly<Record<ThemeName, string>> = {
  light: "Light",
  dark: "Dark",
  "high-contrast": "High contrast",
};

/**
 * The layouts the "Layout" group lists: every selectable (ready) layout, shown only when at least
 * one layout besides `classic` is ready. Until then the group is absent and the menu is exactly
 * what it was before PRP-142 (clarification 5).
 */
export function menuLayoutIds(selectable: readonly LayoutId[]): readonly LayoutId[] {
  return selectable.some((id) => id !== "classic") ? selectable : [];
}

/**
 * Shows the display role(s), the layout, theme mode, UI style and pack pickers and the sandbox
 * switch, and offers
 * sign out (which also clears the remembered domain). Theme and sandbox choices are UI
 * preferences only; they never change what the API allows.
 */
export function UserMenu(): ReactElement {
  const { label } = useRoles();
  const data = useDomainData();
  const themeName = useThemeStore((s) => s.themeName);
  const packId = useThemeStore((s) => s.packId);
  const setTheme = useThemeStore((s) => s.setTheme);
  const setPack = useThemeStore((s) => s.setPack);
  const styleId = useThemeStore((s) => s.styleId);
  const setStyle = useThemeStore((s) => s.setStyle);
  const layoutId = useThemeStore((s) => s.layoutId);
  const setLayout = useThemeStore((s) => s.setLayout);
  const layoutIds = menuLayoutIds(useThemeStore((s) => s.selectableLayoutIds));
  return (
    <>
      <SandboxToggle />
      <Menu
        checkedValues={{
          mode: [themeName],
          pack: [packId],
          style: [styleId],
          layout: [layoutId],
        }}
        onCheckedValueChange={(_event, { name, checkedItems }) => {
          const value = checkedItems[0];
          if (name === "layout" && isLayoutId(value)) setLayout(value);
          if (name === "mode" && isThemeName(value)) setTheme(value);
          if (name === "pack" && isThemePackId(value)) setPack(value);
          if (name === "style" && isUiStyleId(value)) setStyle(value);
        }}
      >
        <MenuTrigger disableButtonEnhancement>
          <Button appearance="subtle">{`Account: ${label}`}</Button>
        </MenuTrigger>
        <MenuPopover>
          <MenuList>
            {layoutIds.length > 0 ? (
              <>
                <MenuGroup>
                  <MenuGroupHeader>Layout</MenuGroupHeader>
                  {layoutIds.map((id) => (
                    <MenuItemRadio key={id} name="layout" value={id}>
                      {UI_LAYOUTS[id].displayName}
                    </MenuItemRadio>
                  ))}
                </MenuGroup>
                <MenuDivider />
              </>
            ) : null}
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
              <MenuGroupHeader>UI style</MenuGroupHeader>
              {UI_STYLE_IDS.map((id) => (
                <MenuItemRadio key={id} name="style" value={id}>
                  {UI_STYLES[id].displayName}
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
