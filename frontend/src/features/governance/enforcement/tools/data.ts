import { createQueryHook } from "../../../../api/index.js";
import { toolBindingsPath } from "./paths";
import type { ToolBindingList } from "./types";

/** The tool, MCP-server and MCP-client bindings of one domain (`govpolicy.read` there). */
export const useToolBindings = createQueryHook<{ domainId: string }, ToolBindingList>({
  key: "governance-enforcement-tool-bindings",
  fetcher: (client, p, signal) =>
    client.get<ToolBindingList>(toolBindingsPath(p.domainId), undefined, signal),
});
