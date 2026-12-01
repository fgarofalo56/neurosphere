import type { ReactElement } from "react";
import { LoadingState } from "../../../design-system";
import { useNeighbors } from "../explorerHooks";
import { EntityLink } from "../explorerParts";
import { HISTORY_STRINGS } from "./strings";

const H = HISTORY_STRINGS;

/**
 * The entity's current declared data scopes: its outgoing `reads` and `writes` edges, taken from
 * the lineage neighbors route the entity page already uses (no new route). Relationships are not
 * versioned with the entity, so this is a present-state list, not part of any diff.
 */
export function DeclaredScopes({ entityId }: { readonly entityId: string }): ReactElement {
  const neighbors = useNeighbors({ entityId });
  return (
    <section aria-label={H.scopesTitle} data-testid="declared-scopes">
      <h3>{H.scopesTitle}</h3>
      <p data-testid="declared-scopes-note">{H.scopesNote}</p>
      {neighbors.isError ? (
        <p role="alert">{H.scopesFailed}</p>
      ) : neighbors.data === undefined ? (
        <LoadingState label={H.scopesLoading} rows={2} />
      ) : (
        <ScopeList entityId={entityId} result={neighbors.data} />
      )}
    </section>
  );
}

function ScopeList(props: {
  readonly entityId: string;
  readonly result: NonNullable<ReturnType<typeof useNeighbors>["data"]>;
}): ReactElement {
  const { entityId, result } = props;
  const edges = result.edges.filter(
    (e) =>
      e.source_id === entityId && (e.relation_type === "reads" || e.relation_type === "writes"),
  );
  if (edges.length === 0) return <p data-testid="declared-scopes-none">{H.scopesNone}</p>;
  return (
    <ul data-testid="declared-scopes-list">
      {edges.map((edge) => {
        const node = result.nodes.find((n) => n.id === edge.target_id);
        return (
          <li key={edge.edge_id} data-testid="declared-scope" data-relation={edge.relation_type}>
            {edge.relation_type === "reads" ? H.reads : H.writes}:{" "}
            <EntityLink id={edge.target_id}>{node?.display_name ?? edge.target_id}</EntityLink>
          </li>
        );
      })}
    </ul>
  );
}
