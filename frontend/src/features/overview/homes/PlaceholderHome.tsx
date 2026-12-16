import type { ReactElement } from "react";
import { Link } from "react-router";

/**
 * Stand-in home of a layout whose module is not ready (PRP-142 item 1). No user reaches it: a
 * layout with `ready: false` is never selectable. It makes no request.
 */
export function PlaceholderHome({ layoutName }: { readonly layoutName: string }): ReactElement {
  return (
    <section aria-labelledby="placeholder-home-title">
      <h1 id="placeholder-home-title">NeuroSphere</h1>
      <p>{`The ${layoutName} home is not built yet.`}</p>
      <p>
        <Link to="/map/table">Open the estate table</Link>
      </p>
    </section>
  );
}
