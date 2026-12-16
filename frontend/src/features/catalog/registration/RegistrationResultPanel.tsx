import { Button } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { Panel, StatusPill, humanizeId } from "../../../design-system";
import type { RegistrationExtras } from "./fields";
import type { EdgeResult } from "./api";
import { REGISTRATION_STRINGS } from "./strings";

const R = REGISTRATION_STRINGS.result;

export function warningText(code: string): string {
  return R.warnings[code] ?? R.unknownWarning(code);
}

export function reasonText(code: string): string {
  return R.reasons[code] ?? R.unknownReason(code);
}

export function registrationDiffRows(
  extras: RegistrationExtras,
): readonly { field: string; before: string; after: string }[] {
  const D = REGISTRATION_STRINGS.diff;
  const rows: { field: string; before: string; after: string }[] = [];
  if (extras.ownerId !== "") rows.push({ field: D.owner, before: D.none, after: extras.ownerId });
  for (const scope of extras.scopes) {
    rows.push({
      field: D.scope(scope.relation, scope.targetId),
      before: D.none,
      after: scope.targetId,
    });
  }
  return rows;
}

export interface RegistrationResultPanelProps {
  readonly entityId: string;
  readonly warnings: readonly string[];
  /** Per-edge results; empty when none was requested; null while the requests are running. */
  readonly results: readonly EdgeResult[] | null;
  readonly onDone: () => void;
}

/**
 * What the save did. The entity save is reported first and on its own: a failed relationship
 * never hides it, and nothing here claims the registration is complete.
 */
export function RegistrationResultPanel(props: RegistrationResultPanelProps): ReactElement {
  const { entityId, warnings, results, onDone } = props;
  const list = results ?? [];
  const created = list.filter((r) => r.outcome === "created").length;
  const existed = list.filter((r) => r.outcome === "existed").length;
  const failed = list.filter((r) => r.outcome === "failed").length;
  return (
    <Panel title={R.title} testId="registration-result">
      <p role="status" data-testid="registration-entity-saved">
        {R.entitySaved(entityId)}
      </p>
      {warnings.length === 0 ? null : (
        <div role="alert" data-testid="registration-warning">
          <strong>{R.warningTitle}</strong>
          <ul>
            {warnings.map((code) => (
              <li key={code} data-testid="registration-warning-item" data-code={code}>
                {warningText(code)}
              </li>
            ))}
          </ul>
        </div>
      )}
      <h3>{R.edgesTitle}</h3>
      {results === null ? (
        <p data-testid="registration-edges-pending">{R.pending}</p>
      ) : results.length === 0 ? (
        <p>{R.noEdges}</p>
      ) : (
        <>
          <p data-testid="registration-edge-summary">{R.summary(created, existed, failed)}</p>
          <ul data-testid="registration-edge-results">
            {results.map((r) => (
              <li
                key={r.key}
                data-testid="edge-result"
                data-outcome={r.outcome}
                data-relation={r.relation}
                data-target={r.targetId}
              >
                <StatusPill
                  label={
                    r.outcome === "created"
                      ? R.created
                      : r.outcome === "existed"
                        ? R.existed
                        : R.failed
                  }
                  tone={
                    r.outcome === "failed" ? "danger" : r.outcome === "created" ? "success" : "info"
                  }
                />{" "}
                {r.relation}: {r.targetLabel === "" ? humanizeId(r.targetId) : r.targetLabel}
                {r.outcome === "failed" && r.reason !== undefined ? (
                  <>
                    {" "}
                    <code data-testid="edge-reason">{r.reason}</code> {reasonText(r.reason)}
                  </>
                ) : null}
              </li>
            ))}
          </ul>
        </>
      )}
      <Button
        appearance="primary"
        data-testid="registration-done"
        disabled={results === null}
        onClick={onDone}
      >
        {R.done}
      </Button>
    </Panel>
  );
}
