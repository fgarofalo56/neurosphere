import { PlaceholderShell } from "./layouts/shared/PlaceholderShell";

/**
 * Test support (PRP-142 item 12): the Briefing module as the bare contract shell, for tests outside
 * `app/` that exercise the shared chrome and the one navigation model, which the contract shell
 * draws inline. They use it as a `vi.mock` factory for the briefing module, so no test under
 * `features/` names the layout layer's shell files itself.
 */
export function contractBriefingMock() {
  return {
    briefingLayoutModule: {
      Shell: PlaceholderShell,
      Home: () => <h1>NeuroSphere</h1>,
      ready: true,
    },
  };
}
