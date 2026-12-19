import {
  Button,
  Field,
  MessageBar,
  MessageBarBody,
  MessageBarTitle,
  Select,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  Panel,
  StatusPill,
  Timestamp,
} from "../../../../design-system";
import { LabelSourceBanner } from "../../../admin/labels/LabelSourceBanner";
import { EntityRef } from "../../explorerParts";
import { CATALOG_EXPLORER_ROUTE } from "../../paths";
import { ProblemView } from "../AccessResults";
import { useCouldAccess } from "./hooks";
import { COULD_STRINGS as S } from "./strings";
import type { CouldAccessLevel, CouldBody, CouldPlane, CouldResponse, CouldRowView } from "./types";

const useStyles = makeStyles({
  row: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "flex-end",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalS,
  },
});

type PresetKey = "writePii" | "readRestricted";

const PRESETS: Readonly<
  Record<PresetKey, Pick<CouldBody, "sensitivity_categories" | "classifications" | "min_access">>
> = {
  writePii: { sensitivity_categories: ["pii"], min_access: "write" },
  readRestricted: { classifications: ["restricted"], min_access: "read" },
};

function isPreset(value: string): value is PresetKey {
  return value === "writePii" || value === "readRestricted";
}

function isLevel(value: string): value is CouldAccessLevel {
  return value === "read" || value === "write" || value === "admin";
}

function isPlane(value: string): value is CouldPlane {
  return value === "any" || value === "control" || value === "data";
}

function didText(did: boolean | null): string {
  if (did === null) return S.table.didUnknown;
  return did ? S.table.didYes : S.table.didNo;
}

function CouldTable({ rows }: { readonly rows: readonly CouldRowView[] }): ReactElement {
  return (
    <DataTable
      label={S.table.label}
      rows={rows}
      getRowId={(r) => `${r.asset_id}|${r.entitled_to_edge_id}|${r.subject_id}`}
      getRowProps={(r) => ({ "data-testid": "could-row", "data-subject": r.subject_id })}
      columns={[
        {
          key: "subject",
          header: S.table.subject,
          render: (r) => (
            <EntityRef id={r.subject_id} name={r.subject_name} kind={r.subject_type} />
          ),
        },
        {
          key: "identity",
          header: S.table.identity,
          render: (r) => <EntityRef id={r.identity_id} name={r.identity_name} kind="identity" />,
        },
        {
          key: "grant",
          header: S.table.grant,
          render: (r) => `${r.role_or_permission} (${r.grant_kind})`,
        },
        { key: "access", header: S.table.access, render: (r) => r.access },
        { key: "plane", header: S.table.plane, render: (r) => r.plane },
        {
          key: "asset",
          header: S.table.asset,
          render: (r) => <EntityRef id={r.asset_id} name={r.asset_name} kind="data asset" />,
        },
        {
          key: "did",
          header: S.table.did,
          render: (r) => (
            <StatusPill label={didText(r.did)} tone={r.did === true ? "info" : "neutral"} />
          ),
        },
        {
          key: "last",
          header: S.table.lastObserved,
          render: (r) => <Timestamp value={r.last_observed} />,
        },
        {
          key: "evidence",
          header: S.table.evidence,
          render: (r) => (
            <ul aria-label={S.table.evidence} style={{ margin: 0, paddingLeft: "1em" }}>
              {r.evidence_ids.map((id) => (
                <li key={id}>
                  <code data-slot="entity-id">{id}</code>
                </li>
              ))}
            </ul>
          ),
        },
      ]}
    />
  );
}

function CoverageBanner({ data }: { readonly data: CouldResponse }): ReactElement {
  const c = data.coverage;
  return (
    <MessageBar intent="warning" role="status" data-testid="could-coverage">
      <MessageBarBody>
        <MessageBarTitle>{S.coverage.title}</MessageBarTitle>
        {c.state === "not_collected" ? S.coverage.notCollected : S.coverage.partial}{" "}
        {Object.entries(c.identities_by_state)
          .map(([state, n]) => S.coverage.identities(state, n))
          .join("; ")}
        .{" "}
        {c.subjects_without_identity === null
          ? ""
          : S.coverage.withoutIdentity(c.subjects_without_identity)}{" "}
        {S.coverage.planes(c.planes_collected)}{" "}
        {S.coverage.fresh(c.oldest_collected_at, c.newest_collected_at)} {c.data_plane_statement}
      </MessageBarBody>
    </MessageBar>
  );
}

function PartialBanner({ data }: { readonly data: CouldResponse }): ReactElement {
  const why =
    data.truncated_reason === null
      ? S.reasonUnknown
      : (S.reasons[data.truncated_reason] ?? S.reasonUnknown);
  return (
    <MessageBar intent="warning" role="status" data-testid="could-partial">
      <MessageBarBody>
        <MessageBarTitle>{S.partialTitle}</MessageBarTitle>
        {S.partial(why, data.assets_scanned)}
      </MessageBarBody>
    </MessageBar>
  );
}

function CouldResults({ data }: { readonly data: CouldResponse }): ReactElement {
  return (
    <>
      <CoverageBanner data={data} />
      <LabelSourceBanner coverage={data.label_coverage ?? null} />
      {data.truncated ? <PartialBanner data={data} /> : null}
      <p data-testid="could-summary">{S.summary(data.rows.length, data.assets.length)}</p>
      {data.rows.length === 0 ? (
        <EmptyStateWithNext
          title={S.empty}
          next={{ label: "Browse the catalog", to: `/${CATALOG_EXPLORER_ROUTE}` }}
          testId="could-empty"
        />
      ) : (
        <CouldTable rows={data.rows} />
      )}
    </>
  );
}

/** The who-could question: entitlements collected for run-as identities, beside what was observed. */
export function CouldPanel(): ReactElement {
  const styles = useStyles();
  const mutation = useCouldAccess();
  const [preset, setPreset] = useState<PresetKey>("writePii");
  const [access, setAccess] = useState<CouldAccessLevel>("write");
  const [plane, setPlane] = useState<CouldPlane>("any");
  const busy = mutation.isPending;

  const run = (): void => {
    mutation.mutate({
      ...PRESETS[preset],
      min_access: access,
      plane,
      include_unassessed: false,
    });
  };

  return (
    <Panel title={S.title} landmark="region" testId="question-could">
      <div className={styles.row}>
        <Field label={S.presets.label}>
          <Select
            value={preset}
            onChange={(_e, d) => {
              if (isPreset(d.value)) {
                setPreset(d.value);
                setAccess(PRESETS[d.value].min_access);
              }
            }}
          >
            <option value="writePii">{S.presets.writePii}</option>
            <option value="readRestricted">{S.presets.readRestricted}</option>
          </Select>
        </Field>
        <Field label={S.accessLabel}>
          <Select
            value={access}
            onChange={(_e, d) => {
              if (isLevel(d.value)) setAccess(d.value);
            }}
          >
            <option value="read">{S.access.read}</option>
            <option value="write">{S.access.write}</option>
            <option value="admin">{S.access.admin}</option>
          </Select>
        </Field>
        <Field label={S.planeLabel}>
          <Select
            value={plane}
            onChange={(_e, d) => {
              if (isPlane(d.value)) setPlane(d.value);
            }}
          >
            <option value="any">{S.plane.any}</option>
            <option value="control">{S.plane.control}</option>
            <option value="data">{S.plane.data}</option>
          </Select>
        </Field>
        <Button appearance="primary" data-testid="run-could" disabled={busy} onClick={run}>
          {busy ? S.running : S.run}
        </Button>
      </div>
      <p>{S.note}</p>
      {mutation.isPending ? (
        <LoadingState label={S.running} />
      ) : mutation.isError ? (
        <ProblemView error={mutation.error} onRetry={run} />
      ) : mutation.data === undefined ? null : (
        <CouldResults data={mutation.data} />
      )}
    </Panel>
  );
}
