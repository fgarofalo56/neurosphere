import { useEffect, useMemo, type ReactNode } from "react";
import { InteractionStatus, type IPublicClientApplication } from "@azure/msal-browser";
import { MsalProvider, useIsAuthenticated, useMsal } from "@azure/msal-react";
import { createAuthClient, type AuthClient, type IdentitySource } from "./AuthClient";
import { createMsalAuthClient, type MsalAuthClient } from "./msal";
import { OidcAuthProvider } from "./OidcAuthProvider";
import type { OidcAuthClient } from "./oidcClient";
import { registerAuthClient } from "./token";

export interface AuthProviderProps {
  readonly config: IdentitySource;
  readonly children: ReactNode;
  /** Test seam: a prepared client. Used only when its kind is the one `config` asks for. */
  readonly client?: AuthClient | undefined;
  /** Test seam: inject a mocked MSAL instance. Production omits it. */
  readonly instance?: IPublicClientApplication | undefined;
  /** Shown while sign-in is in progress. */
  readonly fallback?: ReactNode;
}

/**
 * UX gate only: an unauthenticated visitor is redirected to sign-in. This is
 * NOT security; the API validates every token and enforces authorization.
 */
function AuthGate({
  apiScope,
  fallback,
  children,
}: {
  apiScope: string;
  fallback: ReactNode;
  children: ReactNode;
}) {
  const { instance, inProgress } = useMsal();
  const authenticated = useIsAuthenticated();

  useEffect(() => {
    const [first] = instance.getAllAccounts();
    if (first !== undefined && instance.getActiveAccount() === null) {
      instance.setActiveAccount(first);
    }
  }, [instance, authenticated]);

  useEffect(() => {
    if (!authenticated && inProgress === InteractionStatus.None) {
      void instance.loginRedirect({ scopes: [apiScope] });
    }
  }, [authenticated, inProgress, instance, apiScope]);

  return <>{authenticated ? children : fallback}</>;
}

function chooseClient(
  config: IdentitySource,
  prepared: AuthClient | undefined,
  instance: IPublicClientApplication | undefined,
): AuthClient {
  const kind = config.identity?.kind ?? "entra";
  if (prepared?.kind === kind) return prepared;
  if (kind === "entra" && instance !== undefined) return createMsalAuthClient(config, instance);
  return createAuthClient(config);
}

/** `kind` decides: the two factories are the only makers of an `AuthClient`. */
function isOidc(client: AuthClient): client is OidcAuthClient {
  return client.kind === "oidc";
}

export function AuthProvider({
  config,
  children,
  client: prepared,
  instance,
  fallback = null,
}: AuthProviderProps) {
  const client = useMemo(
    () => chooseClient(config, prepared, instance),
    [config, prepared, instance],
  );

  useEffect(() => registerAuthClient(client), [client]);

  if (isOidc(client)) {
    return (
      <OidcAuthProvider client={client} fallback={fallback}>
        {children}
      </OidcAuthProvider>
    );
  }
  return (
    <MsalProvider instance={(client as MsalAuthClient).instance}>
      <AuthGate apiScope={config.apiScope} fallback={fallback}>
        {children}
      </AuthGate>
    </MsalProvider>
  );
}
