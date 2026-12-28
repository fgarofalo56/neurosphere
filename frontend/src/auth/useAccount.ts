import { createContext, useContext } from "react";
import { useMsal } from "@azure/msal-react";
import type { AuthAccount } from "./AuthClient";

/** The account of a generic OIDC sign-in; `undefined` below MSAL, which has its own context. */
export const OidcAccountContext = createContext<AuthAccount | null | undefined>(undefined);

/** The signed-in account of whichever provider is active. */
export function useAccount(): AuthAccount | null {
  const oidc = useContext(OidcAccountContext);
  const { instance, accounts } = useMsal();
  if (oidc !== undefined) return oidc;
  const account = instance.getActiveAccount() ?? accounts[0] ?? null;
  return account === null
    ? null
    : { id: account.homeAccountId, roles: account.idTokenClaims?.["roles"] };
}
