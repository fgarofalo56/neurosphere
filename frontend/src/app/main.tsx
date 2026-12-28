import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { AuthClient } from "../auth";
import { App, type AppProps } from "./App";
import { appRoutes } from "./appRoutes";
import { useAppNavItems } from "./workspaceNav";

async function loadAuthClient(): Promise<AuthClient | undefined> {
  // e2e builds only: a fake MSAL client so tests need no tenant. Production
  // modes never take this branch, so the stub is tree-shaken out of the bundle.
  // A config with `identity.kind: "oidc"` ignores it and runs the real OIDC client.
  if (import.meta.env.MODE === "e2e") {
    const { createStubAuthClient } = await import("../../tests/e2e-support/stubMsal");
    return createStubAuthClient();
  }
  if (import.meta.env.MODE === "demo") {
    // Local demo only (`pnpm demo`): same stub sign-in as e2e, as the Steward persona so the
    // demo shows write-capable pages. Dead code in production builds.
    const { createStubAuthClient } = await import("../../tests/e2e-support/stubMsal");
    return createStubAuthClient(["Steward"]);
  }
  return undefined;
}

async function renderApp(authClient: AuthClient | undefined): Promise<ReactNode> {
  const props: AppProps = { extraRoutes: appRoutes, useNavItems: useAppNavItems, authClient };
  if (import.meta.env.MODE === "demo") {
    const demo = await import("./demo");
    return demo.withDemoBanner(<App {...props} configLoader={demo.demoConfigLoader} />);
  }
  return <App {...props} />;
}

const container = document.getElementById("root");
if (container === null) throw new Error("Missing #root element");
const root = createRoot(container);

void loadAuthClient()
  .then(renderApp)
  .then((tree) => {
    root.render(<StrictMode>{tree}</StrictMode>);
  });
