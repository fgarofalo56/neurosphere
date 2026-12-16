/**
 * EstateMap: the canvas of the Map layout's home (PRP-142). It is the heavy half of the estate
 * map: it imports `MapCanvas` and so sigma. Import it only through `./index` (the lazy entry); the
 * type-only imports of this file are erased and safe anywhere.
 *
 * It reuses the page's building blocks (viewport hooks, `MapGraph`, realtime feed, reduced motion,
 * `MapCanvas`) and adds no renderer and no layout engine. Level of detail follows the scaling rule
 * in `appearance.ts`: up to 150 nodes everything, 151 to 400 no halos and few labels, above 400
 * each cluster is one node with its member count; it expands on click or Enter through the
 * viewport request with `cluster_id`. The server budget (NODE_BUDGET, 2000) stays the limit and
 * the truncation notice shows when it is reached.
 *
 * Props:
 * - `domainId`: the selected domain (required; the product is scoped to one domain). Re-key the
 *   component per domain, as the page does, so state never leaks across domains.
 * - `onSelect(selection | null)`: called when the selected node changes, so an inspector can open.
 *   The selection also lives in the URL search parameter `node` (kept on replace), as do the map
 *   filters (`node_type`, `tag`, `environment`, `cloud`, `health`, see `useMapFilters`); the
 *   viewport data is in the TanStack query cache. A page route and back to the home therefore
 *   returns to the same slice and selection. The camera position is not kept: the canvas fits.
 * - `ref` (`EstateMapHandle`): `expandCluster(id)`, `centreOn(id)`, `select(id | null)` for a
 *   keyboard or inspector path to everything the canvas can do.
 * - `className`: for the host to size the frame (the frame fills its parent's width).
 * - `scheduler`: test seam for the edge animator.
 * Keyboard: the wrapper is focusable; Enter expands the selected cluster, Escape clears selection.
 */
import {
  MessageBar,
  MessageBarBody,
  MessageBarTitle,
  makeStyles,
} from "@fluentui/react-components";
import {
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactElement,
  type Ref,
} from "react";
import { useSearchParams } from "react-router";
import { useApiClient } from "../../../api/index.js";
import { LoadingState, useUiStyle } from "../../../design-system";
import type { Scheduler } from "../animator";
import { useMapFilters } from "../filters/useMapFilters";
import { createBurstDebouncer, fetchViewport, useLiveUpdates, useViewport } from "../hooks";
import { MapCanvas, type MapCanvasHandle } from "../MapCanvas";
import { MapGraph } from "../mapGraph";
import { buildMapTheme, createDomResolver, type MapTheme } from "../mapTheme";
import { animationGate, useReducedMotion } from "../motion";
import { STRINGS } from "../strings";
import {
  type DeltaMessage,
  type Health,
  type NodeKind,
  type TopologyMessage,
  type ViewportResponse,
} from "../types";

/** URL search parameter holding the selected node id. */
export const ESTATE_NODE_PARAM = "node";

/** What an inspector needs to open for the selected node. */
export interface EstateSelection {
  readonly id: string;
  readonly label: string;
  readonly kind: NodeKind;
  readonly health: Health;
  readonly clusterId: string | null;
  readonly memberCount: number | null;
  /** True for a cluster whose members are not (all) drawn: Enter or `expandCluster` loads them. */
  readonly expandable: boolean;
}

export interface EstateMapHandle {
  expandCluster(clusterId: string): void;
  centreOn(nodeId: string): void;
  select(nodeId: string | null): void;
}

export interface EstateMapProps {
  readonly domainId: string;
  readonly onSelect?: (selection: EstateSelection | null) => void;
  readonly ref?: Ref<EstateMapHandle>;
  readonly className?: string;
  readonly scheduler?: Scheduler;
}

const useStyles = makeStyles({
  root: { display: "grid", rowGap: "8px", minWidth: 0, outlineOffset: "2px" },
});

export function EstateMapCanvas({
  domainId,
  onSelect,
  ref,
  className,
  scheduler,
}: EstateMapProps): ReactElement {
  const styles = useStyles();
  const client = useApiClient();
  const motion = useReducedMotion();
  const uiStyle = useUiStyle();
  const filterState = useMapFilters();
  const filterQuery = filterState.toQuery();
  const filterSignature = filterState.signature;
  const initial = useViewport({ domainId, filters: filterQuery });
  const [params, setParams] = useSearchParams();
  const selectedId = params.get(ESTATE_NODE_PARAM);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<MapCanvasHandle | null>(null);
  const [theme, setTheme] = useState<MapTheme>(() => buildMapTheme(uiStyle, null));
  const [version, setVersion] = useState(0);
  const bump = useCallback(() => setVersion((v) => v + 1), []);
  const [truncated, setTruncated] = useState(false);
  const mapGraph = useMemo(() => new MapGraph(), []);
  const revokedRef = useRef(false);
  const loaded = initial.isSuccess;

  useLayoutEffect(() => {
    const host = hostRef.current;
    const next = buildMapTheme(uiStyle, host === null ? null : createDomResolver(host));
    setTheme((prev) => (prev.key === next.key ? prev : next));
  }, [uiStyle, loaded]);

  const applyPage = useCallback(
    (page: ViewportResponse) => {
      if (revokedRef.current) return;
      mapGraph.upsertNodes(page.nodes);
      mapGraph.upsertEdges(page.edges);
      mapGraph.restyle();
      setTruncated((prev) => prev || page.truncated || page.next_cursor !== null);
      bump();
    },
    [mapGraph, bump],
  );

  const appliedRef = useRef<ViewportResponse | null>(null);
  const appliedSignatureRef = useRef(filterSignature);
  useEffect(() => {
    const data = initial.data;
    if (data === undefined || initial.isPlaceholderData || appliedRef.current === data) return;
    appliedRef.current = data;
    if (appliedSignatureRef.current !== filterSignature) {
      appliedSignatureRef.current = filterSignature;
      mapGraph.clear();
      setTruncated(false);
    }
    applyPage(data);
  }, [initial.data, initial.isPlaceholderData, filterSignature, mapGraph, applyPage]);

  const onDelta = useCallback(
    (delta: DeltaMessage) => {
      if (revokedRef.current) return;
      mapGraph.applyDelta(delta.nodes, delta.edges);
      bump();
    },
    [mapGraph, bump],
  );
  const refetchRef = useRef(initial.refetch);
  refetchRef.current = initial.refetch;
  const burst = useMemo(() => createBurstDebouncer(() => void refetchRef.current()), []);
  useEffect(() => () => burst.cancel(), [burst]);
  const onTopology = useCallback(
    (message: TopologyMessage) => {
      if (revokedRef.current || message.domain_id !== domainId) return;
      if (message.refetch || message.truncated) burst.trigger();
    },
    [domainId, burst],
  );
  const live = useLiveUpdates(domainId, initial.isSuccess, onDelta, onTopology);
  const revoked = live.status === "revoked";
  useEffect(() => {
    if (!revoked) return;
    revokedRef.current = true;
    mapGraph.clear();
    bump();
  }, [revoked, mapGraph, bump]);

  const animateEdges =
    animationGate(motion.reduced, live.status, initial.data?.coverage.state ?? null) === "on";
  useEffect(() => {
    if (revokedRef.current) return;
    mapGraph.restyle({ sizeBy: "tokens", animateEdges, theme });
    bump();
  }, [mapGraph, animateEdges, theme, bump]);

  // Expand a cluster through the existing viewport request with cluster_id. The cluster is marked
  // expanded first, so its members are drawn as they arrive even above the clustering threshold.
  const expanding = useRef(new Set<string>());
  const expandCluster = useCallback(
    (clusterId: string) => {
      if (revokedRef.current || expanding.current.has(clusterId)) return;
      if (!mapGraph.isExpanded(clusterId)) {
        mapGraph.markExpanded(clusterId);
        bump();
      }
      if (mapGraph.remainingBudget <= 0) return;
      expanding.current.add(clusterId);
      void fetchViewport(client, {
        domainId,
        clusterId,
        nodeBudget: mapGraph.remainingBudget,
        filters: filterQuery,
      })
        .then(applyPage)
        .catch(() => undefined)
        .finally(() => expanding.current.delete(clusterId));
    },
    [client, domainId, filterQuery, mapGraph, applyPage, bump],
  );

  const setSelected = useCallback(
    (id: string | null) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (id === null) next.delete(ESTATE_NODE_PARAM);
          else next.set(ESTATE_NODE_PARAM, id);
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  const isCollapsedCluster = useCallback(
    (id: string): boolean => {
      if (!mapGraph.graph.hasNode(id)) return false;
      const a = mapGraph.graph.getNodeAttributes(id);
      return a.kind === "cluster" && !mapGraph.isExpanded(id);
    },
    [mapGraph],
  );

  const onCanvasSelect = useCallback(
    (id: string | null) => {
      setSelected(id);
      // Above the clustering threshold a click on a collapsed cluster expands it.
      if (id !== null && mapGraph.detail === "clustered" && isCollapsedCluster(id)) {
        expandCluster(id);
      }
    },
    [setSelected, mapGraph, isCollapsedCluster, expandCluster],
  );

  useImperativeHandle(
    ref,
    () => ({
      expandCluster,
      centreOn: (id: string) => canvasRef.current?.centreOn(id),
      select: (id: string | null) => {
        setSelected(id);
        if (id !== null) {
          mapGraph.markSearched(id);
          bump();
          canvasRef.current?.centreOn(id);
        }
      },
    }),
    [expandCluster, setSelected, mapGraph, bump],
  );

  // Tell the host which node is selected (null when the id is not in the graph).
  const selection = useMemo<EstateSelection | null>(() => {
    if (selectedId === null || !mapGraph.graph.hasNode(selectedId)) return null;
    const a = mapGraph.graph.getNodeAttributes(selectedId);
    return {
      id: selectedId,
      label: a.label,
      kind: a.kind,
      health: a.metrics.health,
      clusterId: a.clusterId,
      memberCount: a.memberCount,
      expandable: a.kind === "cluster" && !mapGraph.isExpanded(selectedId),
    };
    // `version` bumps whenever the graph changed, so the memo follows deltas and pages.
  }, [selectedId, mapGraph, version]);
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;
  const selectionKey = selection === null ? "" : `${selection.id}|${selection.expandable}`;
  useEffect(() => {
    onSelectRef.current?.(selection);
    // Only a change of the selected node (or its expandable state) is news to the host.
  }, [selectionKey]);

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>): void => {
    if (event.key === "Enter" && selection?.expandable === true) {
      event.preventDefault();
      expandCluster(selection.id);
    } else if (event.key === "Escape" && selectedId !== null) {
      setSelected(null);
    }
  };

  if (initial.isPending) {
    return (
      <div aria-busy="true" data-testid="estate-map-loading" className={className}>
        <LoadingState label={STRINGS.loading} rows={4} />
      </div>
    );
  }

  const atBudget = mapGraph.remainingBudget <= 0;
  const showTruncation = !revoked && (atBudget || truncated);
  return (
    <div
      ref={hostRef}
      className={`${styles.root}${className !== undefined ? ` ${className}` : ""}`}
      data-testid="estate-map"
      data-detail-level={mapGraph.detail}
      tabIndex={0}
      aria-label={STRINGS.mapRegionName}
      role="group"
      onKeyDown={onKeyDown}
    >
      {showTruncation ? (
        <MessageBar intent="warning" data-testid="truncation-banner">
          <MessageBarBody>
            <MessageBarTitle>{STRINGS.truncatedTitle}</MessageBarTitle>
            {STRINGS.truncatedBody("more data is available")}
            {atBudget ? ` ${STRINGS.budgetReached}` : ""}
          </MessageBarBody>
        </MessageBar>
      ) : null}
      <MapCanvas
        ref={canvasRef}
        mapGraph={mapGraph}
        version={version}
        reducedMotion={motion.reduced}
        animateEdges={animateEdges}
        selectedId={selectedId}
        theme={theme}
        onSelect={onCanvasSelect}
        onActivate={(id) => {
          if (isCollapsedCluster(id)) expandCluster(id);
        }}
        {...(scheduler !== undefined && { scheduler })}
      />
    </div>
  );
}

export default EstateMapCanvas;
