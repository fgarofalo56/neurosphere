import { Button, makeStyles, tokens } from "@fluentui/react-components";
import { useQuery } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { Link } from "react-router";
import { useApiClient } from "../../../../api/index.js";
import { EntityName, ErrorState, HealthIndicator, LoadingState } from "../../../../design-system";
import { INSPECTOR_LINKS } from "./inspectorLinks";
import { neighbourhoodPath } from "../../../map/search/useJumpToNode";
import { HEALTH_LABEL, SIZE_METRIC_LABEL, STRINGS, kindLabel } from "../../../map/strings";
import { METRIC_KEYS, type NeighborhoodResponse, type ViewportNode } from "../../../map/types";
import { MAP_HOME_STRINGS as S } from "./strings";

/** What the canvas reports for the selected node (the `EstateSelection` of `features/map`). */
export interface InspectorSelection {
  readonly id: string;
  readonly label: string;
  readonly kind: string;
  readonly memberCount: number | null;
  readonly expandable: boolean;
}

const useStyles = makeStyles({
  root: {
    display: "flex",
    flexDirection: "column",
    rowGap: tokens.spacingVerticalS,
    minWidth: 0,
    boxSizing: "border-box",
    padding: tokens.spacingHorizontalL,
    backgroundColor: tokens.colorNeutralBackground1,
    border: `${tokens.strokeWidthThin} solid ${tokens.colorNeutralStroke2}`,
    borderRadius: tokens.borderRadiusLarge,
    alignSelf: "start",
  },
  head: { display: "flex", alignItems: "center", columnGap: tokens.spacingHorizontalS },
  kind: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200 },
  close: { marginInlineStart: "auto" },
  heading: {
    margin: 0,
    fontSize: tokens.fontSizeBase300,
    fontWeight: tokens.fontWeightSemibold,
  },
  name: { fontSize: tokens.fontSizeBase500, fontWeight: tokens.fontWeightSemibold },
  facts: {
    display: "grid",
    gridTemplateColumns: "auto minmax(0, 1fr)",
    columnGap: tokens.spacingHorizontalM,
    rowGap: tokens.spacingVerticalXXS,
    margin: 0,
  },
  term: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200 },
  value: { margin: 0, overflowWrap: "anywhere" },
  chips: { display: "flex", flexWrap: "wrap", gap: tokens.spacingHorizontalXS },
  links: { listStyle: "none", margin: 0, padding: 0, display: "grid", rowGap: "4px" },
  muted: { margin: 0, color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200 },
});

const MAX_CONNECTED = 8;

function withDomain(path: string, domainId: string): string {
  return `${path}?${new URLSearchParams({ domain_id: domainId }).toString()}`;
}

function metricText(value: number | null): string {
  if (value === null) return S.noData;
  return Number.isInteger(value) ? value.toString() : value.toFixed(2);
}

function errorsText(node: ViewportNode): string {
  const facets = node.facets ?? null;
  const parts: string[] = [];
  if (facets?.error_count != null) parts.push(STRINGS.errorCount(facets.error_count));
  if (facets?.error_rate != null) parts.push(STRINGS.errorRate(facets.error_rate));
  return parts.length > 0 ? parts.join(", ") : S.noData;
}

function Facts({ node }: { readonly node: ViewportNode }): ReactElement {
  const styles = useStyles();
  const facets = node.facets ?? null;
  const tags = facets?.tags ?? [];
  return (
    <dl className={styles.facts} data-testid="inspector-facts">
      {METRIC_KEYS.map((key) => (
        <div key={key} style={{ display: "contents" }}>
          <dt className={styles.term}>{SIZE_METRIC_LABEL[key]}</dt>
          <dd className={styles.value}>{metricText(node.metrics[key])}</dd>
        </div>
      ))}
      <dt className={styles.term}>{STRINGS.recentErrors}</dt>
      <dd className={styles.value}>{errorsText(node)}</dd>
      <dt className={styles.term}>{STRINGS.facetEnvironment}</dt>
      <dd className={styles.value}>{facets?.environment ?? S.noData}</dd>
      <dt className={styles.term}>{STRINGS.facetCloud}</dt>
      <dd className={styles.value}>{facets?.cloud ?? S.noData}</dd>
      <dt className={styles.term}>{STRINGS.facetTags}</dt>
      <dd className={styles.value}>{tags.length > 0 ? tags.join(", ") : STRINGS.facetNone}</dd>
    </dl>
  );
}

export interface EstateInspectorProps {
  readonly domainId: string;
  /** The node id in the URL (`node`); the inspector is open exactly while it is set. */
  readonly nodeId: string;
  /** What the canvas knows of the node; null when the node is not drawn (found by search). */
  readonly selection: InspectorSelection | null;
  /** Focus a node from the "Connected to" list: select it on the canvas. */
  readonly onSelectNode: (id: string) => void;
  readonly onExpand: (id: string) => void;
  readonly onClose: () => void;
}

/**
 * The inspector of the Map home: what the existing node panel shows (kind, health, the size
 * metrics, recent errors, facets, the links to the related views), read through the existing
 * neighbourhood route, plus a keyboard path to the node's neighbours and "Open full page" links.
 * A cluster shows its member count and an Expand button instead; it makes no read. It is a region
 * inside `main`, not an `aside` (a complementary landmark must be top level).
 */
export function EstateInspector({
  domainId,
  nodeId,
  selection,
  onSelectNode,
  onExpand,
  onClose,
}: EstateInspectorProps): ReactElement {
  const styles = useStyles();
  const client = useApiClient();
  const isCluster = selection?.kind === "cluster";
  const query = useQuery<NeighborhoodResponse>({
    queryKey: ["estate-inspector", domainId, nodeId],
    queryFn: ({ signal }) =>
      client.get<NeighborhoodResponse>(neighbourhoodPath(domainId, nodeId), undefined, signal),
    enabled: !isCluster,
    staleTime: 30_000,
  });
  const node = query.data?.nodes.find((n) => n.id === nodeId);
  const neighbours = (query.data?.nodes ?? []).filter((n) => n.id !== nodeId);
  const label = node?.label ?? selection?.label;
  const kind = node?.kind ?? selection?.kind;
  return (
    <section className={styles.root} aria-label={S.inspectorName} data-testid="estate-inspector">
      <div className={styles.head}>
        <span className={styles.kind}>
          {kind === undefined ? S.inspectorName : kindLabel(kind)}
        </span>
        <Button className={styles.close} appearance="subtle" size="small" onClick={onClose}>
          {S.inspectorClose}
        </Button>
      </div>
      <div className={styles.name}>
        {label === undefined ? null : <EntityName name={label} id={nodeId} kind={kind} />}
      </div>

      {isCluster && selection !== null ? (
        <>
          <p className={styles.muted} data-testid="inspector-members">
            {selection.memberCount === null ? S.noData : STRINGS.members(selection.memberCount)}
          </p>
          {selection.expandable ? (
            <div>
              <Button appearance="primary" onClick={() => onExpand(nodeId)}>
                {S.expand}
              </Button>
            </div>
          ) : null}
        </>
      ) : null}

      {!isCluster && query.isPending ? (
        <LoadingState label={S.inspectorLoading} variant="inline" />
      ) : null}
      {!isCluster && query.isError ? (
        <ErrorState title={S.inspectorFailed} onRetry={() => void query.refetch()} />
      ) : null}
      {node !== undefined ? (
        <>
          <HealthIndicator state={node.metrics.health} label={HEALTH_LABEL[node.metrics.health]} />
          <Facts node={node} />
          {neighbours.length > 0 ? (
            <>
              <h3 className={styles.heading}>{S.connectedTo}</h3>
              <div className={styles.chips} data-testid="inspector-connected">
                {neighbours.slice(0, MAX_CONNECTED).map((n) => (
                  <Button key={n.id} size="small" onClick={() => onSelectNode(n.id)}>
                    {n.label}
                  </Button>
                ))}
                {neighbours.length > MAX_CONNECTED ? (
                  <span className={styles.muted}>
                    {S.andMore(neighbours.length - MAX_CONNECTED)}
                  </span>
                ) : null}
              </div>
            </>
          ) : null}
        </>
      ) : null}

      <h3 className={styles.heading}>{S.openFullPage}</h3>
      <ul className={styles.links}>
        <li>
          <Link to={withDomain(INSPECTOR_LINKS.cost, domainId)}>{STRINGS.linkCost}</Link>
        </li>
        <li>
          <Link to={withDomain(INSPECTOR_LINKS.latency, domainId)}>{STRINGS.linkLatency}</Link>
        </li>
        <li>
          <Link to={withDomain(INSPECTOR_LINKS.recommendations, domainId)}>
            {STRINGS.linkRecommendations}
          </Link>
        </li>
        <li>
          <Link to={withDomain(INSPECTOR_LINKS.replay, domainId)}>{STRINGS.linkReplay}</Link>
        </li>
        <li>
          <Link to={withDomain(INSPECTOR_LINKS.mapTable, domainId)}>{S.openInTable}</Link>
        </li>
      </ul>
    </section>
  );
}
