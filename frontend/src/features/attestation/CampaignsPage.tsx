import { Button, Field, Input, Select, makeStyles, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Link } from "react-router";
import { useDerivedAccess } from "../../app/derivedAccess";
import { useSelectedDomain } from "../../app/domain";
import {
  DataTable,
  EmptyStateWithNext,
  LoadingState,
  PageTemplate,
  Panel,
  type DataTableColumn,
} from "../../design-system";
import { NotEnabledState } from "../governance/shared/states";
import { useCampaigns, useCreateCampaign } from "./data";
import { AttestationProblem, StatusText, WriteError } from "./parts";
import { campaignHref } from "./paths";
import { KIND_LABELS, STRINGS, labelOf } from "./strings";
import type { CampaignView } from "./types";

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalL },
  form: { display: "grid", rowGap: tokens.spacingVerticalM, maxWidth: "560px" },
  link: {
    color: tokens.colorBrandForegroundLink,
    textDecorationLine: "none",
    fontWeight: tokens.fontWeightSemibold,
    ":hover": { textDecorationLine: "underline" },
  },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
});

function numbers(text: string): number[] {
  return text
    .split(",")
    .map((t) => t.trim())
    .filter((t) => t !== "")
    .map(Number);
}

function CreateCampaignForm({ domainId }: { readonly domainId: string }): ReactElement {
  const styles = useStyles();
  const create = useCreateCampaign();
  const [id, setId] = useState("");
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState("agent_attestation");
  const [due, setDue] = useState("");
  const [cadence, setCadence] = useState("");
  const [offsets, setOffsets] = useState("7, 1");
  const [escalation, setEscalation] = useState("7");
  const [done, setDone] = useState(false);
  const ready = id.trim() !== "" && title.trim() !== "" && /^\d{4}-\d{2}-\d{2}$/.test(due.trim());
  const submit = async (): Promise<void> => {
    setDone(false);
    try {
      await create.mutateAsync({
        domainId,
        body: {
          campaign_id: id.trim(),
          title: title.trim(),
          attestation_kind: kind,
          first_due_at: `${due.trim()}T00:00:00Z`,
          cadence_days: cadence.trim() === "" ? null : Number(cadence),
          reminder_offsets_days: numbers(offsets),
          escalation_days: Number(escalation),
        },
      });
      setDone(true);
      setId("");
      setTitle("");
    } catch {
      // Shown by WriteError from the mutation state.
    }
  };
  return (
    <Panel title={STRINGS.create.title} landmark="region">
      <form
        className={styles.form}
        data-testid="create-campaign-form"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <Field label={STRINGS.create.id} hint={STRINGS.create.idHint} required>
          <Input value={id} onChange={(_e, d) => setId(d.value)} />
        </Field>
        <Field label={STRINGS.create.name} required>
          <Input value={title} onChange={(_e, d) => setTitle(d.value)} />
        </Field>
        <Field label={STRINGS.create.kind}>
          <Select value={kind} onChange={(_e, d) => setKind(d.value)}>
            {Object.entries(KIND_LABELS).map(([key, text]) => (
              <option key={key} value={key}>
                {text}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={STRINGS.create.due} required>
          <Input value={due} placeholder="2027-01-31" onChange={(_e, d) => setDue(d.value)} />
        </Field>
        <Field label={STRINGS.create.cadence}>
          <Input value={cadence} inputMode="numeric" onChange={(_e, d) => setCadence(d.value)} />
        </Field>
        <Field label={STRINGS.create.offsets}>
          <Input value={offsets} onChange={(_e, d) => setOffsets(d.value)} />
        </Field>
        <Field label={STRINGS.create.escalation}>
          <Input
            value={escalation}
            inputMode="numeric"
            onChange={(_e, d) => setEscalation(d.value)}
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

function CampaignList({
  domainId,
  canManage,
}: {
  readonly domainId: string;
  readonly canManage: boolean;
}): ReactElement {
  const styles = useStyles();
  const query = useCampaigns({ domainId });
  let body: ReactElement;
  if (query.isError) {
    body = (
      <AttestationProblem
        error={query.error}
        title={STRINGS.loadFailed}
        onRetry={() => void query.refetch()}
      />
    );
  } else if (query.isPending) {
    body = (
      <div aria-busy="true">
        <LoadingState label={STRINGS.loading} rows={3} />
      </div>
    );
  } else if (!query.data.available) {
    body = (
      <NotEnabledState
        what={STRINGS.notEnabled}
        testId="attestation-off"
        detail={`(${query.data.unavailable_reason ?? "attestation_unconfigured"})`}
      />
    );
  } else if (query.data.items.length === 0) {
    body = (
      <EmptyStateWithNext
        testId="empty-state"
        title={STRINGS.campaignsEmptyTitle}
        description={STRINGS.campaignsEmptyBody}
        nextText={STRINGS.campaignsEmptyNext}
      />
    );
  } else {
    const columns: readonly DataTableColumn<CampaignView>[] = [
      {
        key: "campaign",
        header: STRINGS.columns.campaign,
        minWidth: "240px",
        render: (c) => (
          <Link to={campaignHref(c.domain_id, c.campaign_id)} className={styles.link}>
            {c.title}
          </Link>
        ),
      },
      {
        key: "kind",
        header: STRINGS.columns.kind,
        render: (c) => labelOf(KIND_LABELS, c.attestation_kind),
      },
      {
        key: "status",
        header: STRINGS.columns.status,
        render: (c) => <StatusText status={c.status} />,
      },
      { key: "first", header: STRINGS.columns.first, render: (c) => c.first_due_at },
      {
        key: "cadence",
        header: STRINGS.columns.cadence,
        render: (c) =>
          c.cadence_days === null ? STRINGS.noCadence : STRINGS.everyDays(c.cadence_days),
      },
    ];
    body = (
      <DataTable
        label={STRINGS.campaignTableLabel}
        columns={columns}
        rows={query.data.items}
        getRowId={(c) => c.campaign_id}
        getRowProps={() => ({ "data-testid": "campaign-row" })}
      />
    );
  }
  return (
    <div className={styles.stack}>
      {body}
      {canManage ? <CreateCampaignForm domainId={domainId} /> : null}
    </div>
  );
}

/** The campaigns of one domain: their state and schedule, and a form for a steward to add one. */
export function CampaignsPage(): ReactElement {
  const { domainId } = useSelectedDomain();
  const access = useDerivedAccess();
  const canManage = access.permissions.has("attestation.manage");
  return (
    <PageTemplate
      title={STRINGS.campaignsTitle}
      summary={STRINGS.campaignsSummary}
      data-testid="campaigns-page"
    >
      {domainId === "" ? (
        <EmptyStateWithNext
          testId="domain-required"
          title={STRINGS.domainRequired}
          nextText={STRINGS.domainNext}
        />
      ) : (
        <CampaignList key={domainId} domainId={domainId} canManage={canManage} />
      )}
    </PageTemplate>
  );
}
