import type { ReactElement } from "react";
import { DataTable, EmptyStateWithNext, type DataTableColumn } from "../../design-system";
import { EntityId, WithIds } from "./parts";
import { METHOD_LABELS, ORIGIN_LABELS, STRINGS, dayOf, labelOf, personLabel } from "./strings";
import type { FindingCounts, SafetyRecord } from "./types";

const S = STRINGS.safety;
const LEVELS: readonly (keyof FindingCounts)[] = ["critical", "high", "medium", "low", "info"];

function count(value: number | null): string {
  return value === null ? S.notReported : String(value);
}

function passText(passed: boolean | null): string {
  if (passed === null) return S.notReported;
  return passed ? S.passTrue : S.passFalse;
}

/** Who, when, method and dataset of each stored record; an unknown count says "not reported". */
export function SafetyRecordsTable({
  records,
  truncated,
  canRecord,
}: {
  readonly records: readonly SafetyRecord[];
  readonly truncated: boolean;
  readonly canRecord: boolean;
}): ReactElement {
  if (records.length === 0) {
    return (
      <EmptyStateWithNext
        testId="safety-empty"
        title={S.empty}
        nextText={canRecord ? S.emptyNext : STRINGS.subjectNext}
      />
    );
  }
  const columns: readonly DataTableColumn<SafetyRecord>[] = [
    {
      key: "who",
      header: S.who,
      render: (r) => <span title={r.recorded_by}>{personLabel(r.recorded_by)}</span>,
    },
    { key: "when", header: S.when, render: (r) => dayOf(r.performed_at) },
    {
      key: "method",
      header: S.method,
      render: (r) => `${labelOf(METHOD_LABELS, r.method)} (${labelOf(ORIGIN_LABELS, r.origin)})`,
    },
    {
      key: "dataset",
      header: S.dataset,
      render: (r) =>
        r.dataset === null ? (
          S.notReported
        ) : (
          <EntityId id={`${r.dataset.dataset_id} ${r.dataset.dataset_version}`} />
        ),
    },
    {
      key: "counts",
      header: S.counts,
      minWidth: "220px",
      render: (r) => LEVELS.map((level) => count(r.findings_by_severity[level])).join(", "),
    },
    { key: "pass", header: S.passFlag, render: (r) => passText(r.passed) },
    {
      key: "evidence",
      header: S.evidence,
      minWidth: "220px",
      render: (r) =>
        r.evidence_refs.length === 0
          ? S.notReported
          : r.evidence_refs.map((ref) => (
              <div key={ref}>
                <WithIds text={ref} />
              </div>
            )),
    },
  ];
  return (
    <div>
      <DataTable
        label={S.label}
        columns={columns}
        rows={records}
        getRowId={(r) => r.record_id}
        getRowProps={() => ({ "data-testid": "safety-row" })}
      />
      {truncated ? <p data-testid="safety-truncated">{S.truncated}</p> : null}
    </div>
  );
}
