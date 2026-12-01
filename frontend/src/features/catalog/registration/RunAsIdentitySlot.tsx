import type { ReactElement } from "react";

/**
 * Reserved slot for the agent's run-as identity field. PRP-118 fills it. PRP-76 adds no identity
 * logic here: the component renders nothing and has no state, props that matter or requests.
 * The mount point stays in EntityForm so PRP-118 only edits this file.
 */
export function RunAsIdentitySlot(props: { readonly entityType: string }): ReactElement | null {
  void props.entityType;
  return null;
}
