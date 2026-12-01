import type { ReactElement } from "react";
import { ErrorState, LoadingState } from "../../../design-system";
import type { ApiError } from "../../../api/index.js";
import { useRevisionDiff, isRevisionsUnavailable, type RevisionDiffView } from "./hooks";
import { HISTORY_STRINGS } from "./strings";

const H = HISTORY_STRINGS;

function show(value: unknown): string {
  if (value === null || value === undefined || value === "") return H.noneListed;
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function Members(props: {
  readonly title: string;
  readonly items: readonly string[];
  readonly testId: string;
}): ReactElement {
  return (
    <div>
      <h4>{props.title}</h4>
      {props.items.length === 0 ? (
        <p data-testid={`${props.testId}-none`}>{H.noneListed}</p>
      ) : (
        <ul data-testid={props.testId}>
          {props.items.map((item) => (
            <li key={item}>
              <code>{item}</code>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function RevisionDiffBody({ diff }: { readonly diff: RevisionDiffView }): ReactElement {
  return (
    <div data-testid="revision-diff">
      <h4>{H.fieldChanges}</h4>
      {diff.changes.length === 0 ? (
        <p data-testid="revision-diff-empty">{H.noChanges}</p>
      ) : (
        <ul data-testid="revision-diff-changes">
          {diff.changes.map((row) => (
            <li key={row.path} data-testid="revision-diff-row" data-op={row.op}>
              <strong>{row.path}</strong>: {H.before} <code>{show(row.before)}</code>, {H.after}{" "}
              <code>{show(row.after)}</code>
            </li>
          ))}
        </ul>
      )}
      {diff.truncated ? <p data-testid="revision-diff-truncated">{H.truncated}</p> : null}
      <Members
        title={H.capabilitiesAdded}
        items={diff.capability_changes.added}
        testId="capabilities-added"
      />
      <Members
        title={H.capabilitiesRemoved}
        items={diff.capability_changes.removed}
        testId="capabilities-removed"
      />
      <Members title={H.tagsAdded} items={diff.tag_changes.added} testId="tags-added" />
      <Members title={H.tagsRemoved} items={diff.tag_changes.removed} testId="tags-removed" />
    </div>
  );
}

function problemText(error: ApiError): string {
  return error.status === 404 ? H.diffNotFound : H.diffFailed;
}

/** Loads and shows the diff of two stored versions (from must be lower than to). */
export function RevisionDiff(props: {
  readonly entityId: string;
  readonly from: number | null;
  readonly to: number | null;
}): ReactElement {
  const { entityId, from, to } = props;
  const ready = from !== null && to !== null && from < to;
  const query = useRevisionDiff({ entityId, from: from ?? 0, to: to ?? 0 }, ready);
  if (from === null || to === null) return <p data-testid="revision-diff-pick">{H.pickTwo}</p>;
  if (!ready) return <p data-testid="revision-diff-range">{H.rangeInvalid}</p>;
  if (query.isError) {
    if (isRevisionsUnavailable(query.error)) {
      return <p data-testid="revision-diff-unavailable">{H.unavailable}</p>;
    }
    return (
      <ErrorState
        title={problemText(query.error)}
        onRetry={() => void query.refetch()}
        testId="revision-diff-error"
      />
    );
  }
  if (query.data === undefined) return <LoadingState label={H.diffLoading} rows={3} />;
  return <RevisionDiffBody diff={query.data} />;
}
