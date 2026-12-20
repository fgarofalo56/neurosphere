import { Button, Field, Input, Textarea, makeStyles, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Link } from "react-router";
import { useSelectedDomain } from "../../app/domain";
import { useDerivedAccess } from "../../app/derivedAccess";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  PageTemplate,
  Panel,
  StatusPill,
  type DataTableColumn,
  type StatusTone,
} from "../../design-system";
import { NotEnabledState } from "../governance/shared/states";
import { useCreateSystem, useSystems } from "./data";
import { RecordedTier, RiskProblem, WriteError } from "./parts";
import { systemHref } from "./paths";
import { STATE_LABELS, STRINGS, labelOf } from "./strings";
import type { SystemDetailView } from "./types";

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalL },
  form: {
    display: "grid",
    gridTemplateColumns: "minmax(0, 1fr)",
    rowGap: tokens.spacingVerticalM,
    maxWidth: "640px",
  },
  link: {
    color: tokens.colorBrandForegroundLink,
    textDecorationLine: "none",
    fontWeight: tokens.fontWeightSemibold,
    ":hover": { textDecorationLine: "underline" },
  },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
});

export function stateTone(state: string): StatusTone {
  if (state === "registered") return "success";
  if (state === "draft") return "info";
  return "neutral";
}

function CreateSystemForm({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const create = useCreateSystem();
  const [systemId, setSystemId] = useState("");
  const [name, setName] = useState("");
  const [members, setMembers] = useState("");
  const [intendedUse, setIntendedUse] = useState("");
  const [done, setDone] = useState(false);
  const memberIds = members
    .split(/\r?\n/)
    .map((m) => m.trim())
    .filter((m) => m !== "");
  const ready = systemId.trim() !== "" && name.trim() !== "" && memberIds.length > 0;
  const submit = async (): Promise<void> => {
    setDone(false);
    try {
      await create.mutateAsync({
        domainId,
        body: {
          ai_system_id: systemId.trim(),
          display_name: name.trim(),
          member_ids: memberIds,
          intended_use: intendedUse,
        },
      });
      setDone(true);
      setSystemId("");
      setName("");
      setMembers("");
      setIntendedUse("");
    } catch {
      // Shown by WriteError from the mutation state.
    }
  };
  return (
    <Panel title={STRINGS.create.title} landmark="region">
      <form
        className={styles.form}
        data-testid="create-system-form"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <Field label={STRINGS.create.id} hint={STRINGS.create.idHint} required>
          <Input value={systemId} onChange={(_e, d) => setSystemId(d.value)} />
        </Field>
        <Field label={STRINGS.create.name} required>
          <Input value={name} onChange={(_e, d) => setName(d.value)} />
        </Field>
        <Field label={STRINGS.create.members} hint={STRINGS.create.membersHint} required>
          <Textarea value={members} onChange={(_e, d) => setMembers(d.value)} resize="vertical" />
        </Field>
        <Field label={STRINGS.create.intendedUse}>
          <Textarea
            value={intendedUse}
            onChange={(_e, d) => setIntendedUse(d.value)}
            resize="vertical"
          />
        </Field>
        <WriteError error={create.error} />
        {done ? <p className={styles.muted}>{STRINGS.create.done}</p> : null}
        <div>
          <Button appearance="primary" type="submit" disabled={!ready || create.isPending}>
            {create.isPending ? STRINGS.create.saving : STRINGS.create.submit}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function SystemList({
  domainId,
  canManage,
}: {
  readonly domainId: string;
  readonly canManage: boolean;
}): ReactElement {
  const styles = useStyles();
  const query = useSystems({ domainId });
  if (query.isError) {
    return (
      <RiskProblem
        error={query.error}
        title={STRINGS.loadFailed}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true">
        <LoadingState label={STRINGS.loading} rows={3} />
      </div>
    );
  }
  if (!query.data.available) {
    return (
      <NotEnabledState
        what={STRINGS.notEnabled}
        testId="risk-off"
        detail={`(${query.data.unavailable_reason ?? "risk_register_unconfigured"})`}
      />
    );
  }
  const columns: readonly DataTableColumn<SystemDetailView>[] = [
    {
      key: "system",
      header: STRINGS.columns.system,
      minWidth: "220px",
      render: (s) => (
        <Link to={systemHref(domainId, s.ai_system_id)} className={styles.link}>
          {s.display_name}
        </Link>
      ),
    },
    {
      key: "state",
      header: STRINGS.columns.state,
      render: (s) => (
        <StatusPill label={labelOf(STATE_LABELS, s.state)} tone={stateTone(s.state)} />
      ),
    },
    {
      key: "tier",
      header: STRINGS.columns.tier,
      render: (s) => <RecordedTier determination={s.current_determination} />,
    },
    {
      key: "members",
      header: STRINGS.columns.members,
      render: (s) => STRINGS.membersCount(s.member_ids.length),
    },
  ];
  return (
    <div className={styles.stack}>
      {query.data.items.length === 0 ? (
        <EmptyStateWithNext
          testId="empty-state"
          title={STRINGS.emptyTitle}
          description={STRINGS.emptyBody}
          nextText={canManage ? STRINGS.create.title : STRINGS.domainNext}
        />
      ) : (
        <DataTable
          label={STRINGS.tableLabel}
          columns={columns}
          rows={query.data.items}
          getRowId={(s) => s.ai_system_id}
          getRowProps={() => ({ "data-testid": "risk-system-row" })}
        />
      )}
      {query.data.truncated ? <p className={styles.muted}>{STRINGS.truncated}</p> : null}
      {canManage ? <CreateSystemForm domainId={domainId} /> : null}
    </div>
  );
}

/** The register of one domain: systems, their state and whether a tier was recorded. */
export function RiskRegisterPage(): ReactElement {
  const { domainId } = useSelectedDomain();
  const access = useDerivedAccess();
  const canManage = access.permissions.has("risk.manage");
  return (
    <PageTemplate
      title={STRINGS.pageTitle}
      summary={STRINGS.pageSummary}
      data-testid="risk-register-page"
    >
      {domainId === "" ? (
        <EmptyStateWithNext
          testId="domain-required"
          title={STRINGS.domainRequired}
          nextText={STRINGS.domainNext}
        />
      ) : (
        <SystemList key={domainId} domainId={domainId} canManage={canManage} />
      )}
    </PageTemplate>
  );
}
