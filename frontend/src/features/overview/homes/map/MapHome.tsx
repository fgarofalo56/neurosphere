import { makeStyles, tokens } from "@fluentui/react-components";
import { useCallback, useRef, useState, type ReactElement } from "react";
import { Link, useSearchParams } from "react-router";
import { NO_DOMAINS_MESSAGE, useSelectedDomain } from "../../../../app/domain";
import { EmptyStateWithNext, LoadingState } from "../../../../design-system";
import { MAP_TABLE_PATH } from "../../../map-table/paths";
import { EstateMap, type EstateMapHandle, type EstateSelection } from "../../../map/estate";
import { useMapFilters } from "../../../map/filters/useMapFilters";
import { SearchBox } from "../../../map/search/SearchBox";
import { useSandboxStore } from "../../../sandbox/store";
import { useIsAdmin, useSourceStatus } from "../../../source-status/hooks";
import { EstateInspector } from "./EstateInspector";
import { EstateLegend } from "./EstateLegend";
import { FirstRun } from "./FirstRun";
import { KpiStrip } from "./KpiStrip";
import { SourcesCard, SpendCard } from "./SideCards";
import { MAP_HOME_STRINGS as S } from "./strings";

/** The URL parameter the estate canvas keeps its selection in (see `features/map/estate`). */
const NODE_PARAM = "node";

const useStyles = makeStyles({
  root: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM, minWidth: 0 },
  head: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "baseline",
    columnGap: tokens.spacingHorizontalL,
  },
  titles: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalS },
  title: {
    margin: 0,
    paddingBlockEnd: tokens.spacingVerticalXS,
    fontSize: tokens.fontSizeHero700,
    lineHeight: tokens.lineHeightHero700,
    fontWeight: tokens.fontWeightSemibold,
  },
  summary: {
    margin: 0,
    color: tokens.colorNeutralForeground2,
    lineHeight: tokens.lineHeightBase300,
  },
  tableLink: { marginInlineStart: "auto" },
  toolbar: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalS,
  },
  stage: {
    display: "grid",
    columnGap: tokens.spacingHorizontalM,
    rowGap: tokens.spacingVerticalM,
    gridTemplateColumns: "minmax(0, 1fr)",
    alignItems: "start",
  },
  stageWithInspector: {
    "@media (min-width: 1100px)": { gridTemplateColumns: "minmax(0, 1fr) 300px" },
  },
  canvas: { minWidth: 0 },
  cards: {
    display: "grid",
    gap: tokens.spacingHorizontalM,
    gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
  },
});

function isConnected(state: string): boolean {
  return state === "connected" || state === "connected_no_data";
}

function EstateHome({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const handle = useRef<EstateMapHandle | null>(null);
  const [selection, setSelection] = useState<EstateSelection | null>(null);
  const [params, setParams] = useSearchParams();
  const filters = useMapFilters();
  const { sources } = useSourceStatus();
  const sandbox = useSandboxStore((s) => s.enabled);
  const isAdmin = useIsAdmin();
  const nodeId = params.get(NODE_PARAM);

  /** Select through the canvas when it is mounted, else straight in the URL (same effect). */
  const setNode = useCallback(
    (id: string | null) => {
      if (handle.current !== null) {
        handle.current.select(id);
        return;
      }
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (id === null) next.delete(NODE_PARAM);
          else next.set(NODE_PARAM, id);
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  // First run: real tenant (not the sandbox) with zero or one source connected. No empty canvas.
  if (!sandbox && sources !== undefined) {
    const connected = sources.filter((entry) => isConnected(entry.state)).length;
    if (connected <= 1)
      return <FirstRun sources={sources} connected={connected} isAdmin={isAdmin} />;
  }

  return (
    <section className={styles.root} aria-labelledby="map-home-title" data-testid="map-home">
      <div className={styles.head}>
        <div className={styles.titles}>
          <h1 id="map-home-title" className={styles.title}>
            {S.title}
          </h1>
          <p className={styles.summary}>{S.summary}</p>
        </div>
        <Link
          className={styles.tableLink}
          to={`${MAP_TABLE_PATH}?${new URLSearchParams({ domain_id: domainId }).toString()}`}
          data-testid="map-table-link"
        >
          {S.tableView}
        </Link>
      </div>
      <KpiStrip domainId={domainId} />
      <div className={styles.toolbar} role="search" aria-label={S.searchHeading}>
        <SearchBox domainId={domainId} onSelect={(match) => setNode(match.node.id)} />
        <EstateLegend
          nodeType={filters.filters.node_type}
          onLayer={(value) => void filters.setFilter("node_type", value)}
        />
      </div>
      <div
        className={`${styles.stage} ${nodeId === null ? "" : styles.stageWithInspector}`}
        data-testid="estate-stage"
      >
        <div className={styles.canvas}>
          <EstateMap key={domainId} domainId={domainId} ref={handle} onSelect={setSelection} />
        </div>
        {nodeId === null ? null : (
          <EstateInspector
            domainId={domainId}
            nodeId={nodeId}
            selection={selection !== null && selection.id === nodeId ? selection : null}
            onSelectNode={(id) => setNode(id)}
            onExpand={(id) => handle.current?.expandCluster(id)}
            onClose={() => setNode(null)}
          />
        )}
      </div>
      <div className={styles.cards}>
        {sources === undefined ? null : <SourcesCard sources={sources} />}
        <SpendCard domainId={domainId} />
      </div>
    </section>
  );
}

/**
 * The Map layout's home (`/`): the estate map of the selected domain with a KPI strip, the
 * search and layers, a legend, an inspector for the selected node, the sources and the daily
 * spend. Everything reads what the overview already reads (plus the existing viewport, search and
 * neighbourhood routes of the map); it adds no route and no permission. The canvas is the lazy
 * `EstateMap`, so the renderer chunk loads after this home's first paint. Every canvas task has a
 * keyboard path (search, the result list, the "Connected to" buttons, the inspector links) and a
 * table path (the "Table view" link).
 */
export function MapHome(): ReactElement {
  const { domainId, status } = useSelectedDomain();
  if (domainId === "") {
    return status === "loading" ? (
      <LoadingState label={S.loadingDomains} rows={2} />
    ) : status === "forbidden" || status === "ready" ? (
      <EmptyStateWithNext title={NO_DOMAINS_MESSAGE} nextText={S.noDomainsNext} />
    ) : (
      <EmptyStateWithNext title={S.noDomainSelected} nextText={S.pickDomain} />
    );
  }
  // Re-keyed per domain so selection and viewport state never leak across domains.
  return <EstateHome key={domainId} domainId={domainId} />;
}
