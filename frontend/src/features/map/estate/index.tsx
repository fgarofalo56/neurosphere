/**
 * Light entry of the estate map: a `React.lazy` wrapper around `EstateMap.tsx`, which is the only
 * file that reaches the renderer. Importing this file never imports sigma or graphology; the chunk
 * is fetched when the component first renders. Only types are imported statically.
 */
import { Suspense, lazy, type ReactElement } from "react";
import { LoadingState } from "../../../design-system";
import { STRINGS } from "../strings";
import type { EstateMapHandle, EstateMapProps, EstateSelection } from "./EstateMap";

export type { EstateMapHandle, EstateMapProps, EstateSelection };

const LazyEstateMap = lazy(() => import("./EstateMap"));

/** The Map layout's estate canvas. See `EstateMap.tsx` for the props. */
export function EstateMap(props: EstateMapProps): ReactElement {
  return (
    <Suspense
      fallback={
        <div aria-busy="true" data-testid="estate-map-chunk-loading">
          <LoadingState label={STRINGS.loading} rows={4} />
        </div>
      }
    >
      <LazyEstateMap {...props} />
    </Suspense>
  );
}
