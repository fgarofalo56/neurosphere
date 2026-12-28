import type { AuthClient } from "./AuthClient";

let current: AuthClient | null = null;

/** Called by AuthProvider. Returns an unregister function. */
export function registerAuthClient(client: AuthClient): () => void {
  current = client;
  return () => {
    if (current === client) current = null;
  };
}

/** The ONLY token exit. The active client never logs the token or hands it to anything else. */
export async function getToken(): Promise<string> {
  if (current === null) {
    throw new Error("Auth is not initialised");
  }
  return current.getToken();
}

export async function signOut(): Promise<void> {
  await current?.signOut();
}
