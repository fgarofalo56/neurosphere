import { MessageBar, MessageBarBody, makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  Panel,
  StatusPill,
  type DataTableColumn,
} from "../../../../design-system";
import { PolicyLoadError } from "../../policy/ViolationsPage";
import { useToolBindings } from "./data";
import { TOOL_STRINGS as S } from "./strings";
import type { ToolBindingView } from "./types";

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  statement: { margin: 0 },
  mono: { fontFamily: tokens.fontFamilyMonospace, overflowWrap: "anywhere" },
});

const POINT_ORDER: Record<string, number> = { tool_call: 0, mcp_server: 1, mcp_client: 2 };

function sortRows(items: readonly ToolBindingView[]): ToolBindingView[] {
  return [...items].sort(
    (a, b) =>
      (POINT_ORDER[a.binding.point] ?? 9) - (POINT_ORDER[b.binding.point] ?? 9) ||
      a.binding.policy_id.localeCompare(b.binding.policy_id),
  );
}

/**
 * PRP-113 item 6: the tool, MCP-server and MCP-client bindings of the domain on the PRP-112
 * enforcement page, with the capability statement and the guard's last-24-hour counts. Read only:
 * a mode changes through the policy page's approved `enforcement_mode_change` action.
 */
export function ToolBindingRows({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const query = useToolBindings({ domainId });
  let body: ReactElement;
  if (query.isError) {
    body = <PolicyLoadError error={query.error} />;
  } else if (query.isPending) {
    body = (
      <div aria-busy="true" data-testid="tool-bindings-loading">
        <LoadingState label={S.loading} rows={3} />
      </div>
    );
  } else {
    const rows = sortRows(query.data.items.filter((v) => !v.retired));
    const columns: readonly DataTableColumn<ToolBindingView>[] = [
      {
        key: "point",
        header: S.point,
        render: (v) => S.points[v.binding.point] ?? v.binding.point,
      },
      { key: "policy", header: S.policy, render: (v) => v.binding.policy_id },
      {
        key: "mode",
        header: S.mode,
        render: (v) => {
          const mode = v.binding.mode ?? "audit";
          return (
            <StatusPill
              label={S.modes[mode] ?? mode}
              tone={mode === "enforce" ? "warning" : "info"}
            />
          );
        },
      },
      {
        key: "target",
        header: S.target,
        minWidth: "220px",
        render: (v) =>
          v.binding.target == null ? (
            S.targetAll
          ) : (
            <span className={styles.mono}>{v.binding.target.canonical_id}</span>
          ),
      },
      {
        key: "last24h",
        header: S.last24h,
        render: (v) => <span data-testid="tool-binding-counts">{S.counts(v.last_24h)}</span>,
      },
    ];
    body = (
      <>
        {query.data.guard_state === "disabled" ? (
          <MessageBar intent="warning" data-testid="tool-guard-disabled">
            <MessageBarBody>{S.disabled}</MessageBarBody>
          </MessageBar>
        ) : null}
        {rows.length === 0 ? (
          <div data-testid="tool-bindings-empty">
            <EmptyStateWithNext title={S.empty} nextText={S.emptyNext} />
          </div>
        ) : (
          <DataTable
            label={S.heading}
            columns={columns}
            rows={rows}
            getRowId={(v) => v.binding.binding_id}
            getRowProps={(v) => ({
              "data-testid": "tool-binding-row",
              "data-point": v.binding.point,
            })}
          />
        )}
      </>
    );
  }
  return (
    <Panel title={S.heading} testId="tool-bindings">
      <div className={styles.stack}>
        <p className={styles.statement}>
          <StatusPill label={S.statement} tone="info" testId="tool-capability-statement" />{" "}
          {S.statementDetail}
        </p>
        {body}
      </div>
    </Panel>
  );
}
