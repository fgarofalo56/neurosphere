import { useEffect, useSyncExternalStore, type ReactElement, type ReactNode } from "react";
import { Button } from "@fluentui/react-components";
import type { OidcAuthClient } from "./oidcClient";
import { OidcAccountContext } from "./useAccount";

export interface OidcAuthProviderProps {
  readonly client: OidcAuthClient;
  readonly fallback: ReactNode;
  readonly children: ReactNode;
}

/**
 * UX gate only, like the MSAL one: the API validates every token and enforces authorization.
 * An anonymous visitor goes straight to the issuer. After a failure or a sign-out the person
 * decides, so a refusing issuer cannot cause a redirect loop.
 */
export function OidcAuthProvider({
  client,
  fallback,
  children,
}: OidcAuthProviderProps): ReactElement {
  const status = useSyncExternalStore(client.subscribe, client.status);

  useEffect(() => {
    void client.initialize();
  }, [client]);

  useEffect(() => {
    if (status === "anonymous") void client.signIn();
  }, [client, status]);

  if (status === "signed-in") {
    return (
      <OidcAccountContext.Provider value={client.account()}>{children}</OidcAccountContext.Provider>
    );
  }
  if (status === "failed" || status === "signed-out") {
    return (
      <main>
        <h1>{status === "failed" ? "Sign-in failed" : "Signed out"}</h1>
        {status === "failed" ? (
          <p role="alert">
            The identity provider did not complete the sign-in. Try again, or contact your
            administrator.
          </p>
        ) : null}
        <Button appearance="primary" onClick={() => void client.signIn()}>
          Sign in
        </Button>
      </main>
    );
  }
  return <>{fallback}</>;
}
