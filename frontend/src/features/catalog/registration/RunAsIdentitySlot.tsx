import type { ReactElement } from "react";
import { RunAsField } from "../identity/RunAsField";
import { offersRunAsField, type RunAsValue } from "../identity/types";

/**
 * The run-as identity field PRP-76 reserved for PRP-118. Rendered for the form types that can be
 * a `runs_as` source (agent, tool, mcp_server); EntityForm owns the value and submits it to the
 * run-as route after the entity save.
 */
export function RunAsIdentitySlot(props: {
  readonly entityType: string;
  readonly value: RunAsValue;
  readonly onChange: (value: RunAsValue) => void;
  readonly showProblems: boolean;
}): ReactElement | null {
  if (!offersRunAsField(props.entityType)) return null;
  return (
    <RunAsField value={props.value} onChange={props.onChange} showProblems={props.showProblems} />
  );
}
