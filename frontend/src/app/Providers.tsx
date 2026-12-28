import { useLayoutEffect, useMemo, type ReactElement, type ReactNode } from "react";
import { createApiClient, QueryProvider } from "../api";
import { AuthProvider, getToken, type AuthClient } from "../auth";
import { AppThemeProvider, useThemeStore } from "../design-system";
import { useAppConfig } from "./ConfigContext";
import { DomainProvider } from "./domain";
import { selectableLayoutIds } from "./layouts/registry";

export interface ProvidersProps {
  readonly children: ReactNode;
  /** Test seam: a prepared sign-in client (used by the e2e build only). */
  readonly authClient?: AuthClient | undefined;
}

/**
 * Applies the deployment default theme (pack, mode, UI style, layout) from runtime config before
 * the first paint, so screens that render before the shell (the sign-in redirect) are themed too.
 * A saved user choice still wins inside the store. The layouts whose module is ready are
 * registered first, so a default or stored layout only applies once it is selectable (PRP-142).
 */
function useDeploymentThemeDefault(): void {
  const config = useAppConfig();
  const applyDeploymentDefault = useThemeStore((s) => s.applyDeploymentDefault);
  const setSelectableLayouts = useThemeStore((s) => s.setSelectableLayouts);
  const { defaultThemePack, defaultThemeMode, defaultUiStyle, defaultLayout } = config;
  useLayoutEffect(() => {
    setSelectableLayouts(selectableLayoutIds());
    applyDeploymentDefault({
      ...(defaultThemePack === undefined ? {} : { packId: defaultThemePack }),
      ...(defaultThemeMode === undefined ? {} : { themeName: defaultThemeMode }),
      ...(defaultUiStyle === undefined ? {} : { styleId: defaultUiStyle }),
      ...(defaultLayout === undefined ? {} : { layoutId: defaultLayout }),
    });
  }, [
    applyDeploymentDefault,
    setSelectableLayouts,
    defaultThemePack,
    defaultThemeMode,
    defaultUiStyle,
    defaultLayout,
  ]);
}

/**
 * SINGLE PLACE for provider composition, outermost first. The theme provider
 * wraps the auth provider so the login redirect screen is themed.
 */
export function Providers({ children, authClient }: ProvidersProps): ReactElement {
  const config = useAppConfig();
  useDeploymentThemeDefault();
  const client = useMemo(
    () => createApiClient({ baseUrl: config.apiBaseUrl, getToken }),
    [config.apiBaseUrl],
  );
  return (
    <AppThemeProvider>
      <AuthProvider config={config} client={authClient}>
        <QueryProvider client={client}>
          <DomainProvider>{children}</DomainProvider>
        </QueryProvider>
      </AuthProvider>
    </AppThemeProvider>
  );
}
