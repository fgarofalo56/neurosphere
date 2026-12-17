import { Switch } from "@fluentui/react-components";
import { useEffect, type ReactElement } from "react";
import { useSandboxAvailable } from "./hooks";
import { STRINGS } from "./strings";
import { useSandboxStore } from "./store";

/**
 * Labelled switch. Turning it on shows the banner and the sandbox route family.
 *
 * A deployment without a sandbox (the API says so) gets no switch, and a sandbox mode left on in
 * this browser from another deployment is turned off, so the banner and the nav entry go too.
 */
export function SandboxToggle(): ReactElement | null {
  const enabled = useSandboxStore((s) => s.enabled);
  const setEnabled = useSandboxStore((s) => s.setEnabled);
  const available = useSandboxAvailable();
  useEffect(() => {
    if (!available && enabled) setEnabled(false);
  }, [available, enabled, setEnabled]);
  if (!available) return null;
  return (
    <Switch
      label={STRINGS.toggleLabel}
      checked={enabled}
      onChange={(_event, data) => {
        setEnabled(data.checked);
      }}
    />
  );
}
