import { Button, makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { Link, useSearchParams } from "react-router";
import { useDerivedAccess } from "../../app/derivedAccess";
import {
  DataTable,
  EmptyStateWithNext,
  EntityName,
  LoadingState,
  PageTemplate,
  Panel,
  type DataTableColumn,
} from "../../design-system";
import { useCampaign, useEvidence, useMoveCampaign, useObligations } from "./data";
import { AttestationProblem, StatusText, WriteError } from "./parts";
import { CAMPAIGNS_ROUTE, CAMPAIGN_PARAM } from "./paths";
import { KIND_LABELS, STATEMENT_LABELS, STRINGS, labelOf } from "./strings";
import type { CampaignView, ObligationView } from "./types";

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalL },
  facts: {
    display: "grid",
    gridTemplateColumns: "max-content minmax(0, 1fr)",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalXS,
    margin: 0,
  },
  term: { fontWeight: tokens.fontWeightSemibold },
  detail: { margin: 0, overflowWrap: "anywhere" },
  actions: { display: "flex", flexWrap: "wrap", gap: tokens.spacingHorizontalS },
  counts: { display: "flex", flexWrap: "wrap", gap: tokens.spacingHorizontalL, margin: 0 },
  link: {
    color: tokens.colorBrandForegroundLink,
    textDecorationLine: "none",
    ":hover": { textDecorationLine: "underline" },
  },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
});

const ORDER: Readonly<Record<string, number>> = { overdue: 0, pending: 1, waived: 2, attested: 3 };

function Controls({
  campaign,
  canManage,
}: {
  readonly campaign: CampaignView;
  readonly canManage: boolean;
}): ReactElement | null {
  const styles = useStyles();
  const move = useMoveCampaign();
  if (!canManage || campaign.status === "closed") return null;
  const base = {
    domainId: campaign.domain_id,
    campaignId: campaign.campaign_id,
    etag: campaign.etag,
  };
  const run = async (step: "activate" | "close"): Promise<void> => {
    try {
      await move.mutateAsync({ ...base, move: step });
    } catch {
      // Shown by WriteError from the mutation state.
    }
  };
  return (
    <div className={styles.stack}>
      <div className={styles.actions}>
        {campaign.status === "draft" ? (
          <Button
            appearance="primary"
            disabled={move.isPending}
            data-testid="campaign-activate"
            onClick={() => void run("activate")}
          >
            {STRINGS.activate}
          </Button>
        ) : null}
        <Button
          disabled={move.isPending}
          data-testid="campaign-close"
          onClick={() => void run("close")}
        >
          {STRINGS.close}
        </Button>
      </div>
      <WriteError error={move.error} />
    </div>
  );
}

function Evidence({
  domainId,
  campaignId,
}: {
  readonly domainId: string;
  readonly campaignId: string;
}): ReactElement | null {
  const styles = useStyles();
  const access = useDerivedAccess();
  const allowed = access.permissions.has("evidence.read");
  const query = useEvidence({ domainId, campaignId }, allowed);
  if (!allowed || !query.isSuccess) return null;
  return (
    <Panel title={STRINGS.evidenceTitle} landmark="region" note={STRINGS.evidenceNote}>
      <dl className={styles.facts} data-testid="evidence">
        <dt className={styles.term}>{STRINGS.evidenceDigest}</dt>
        <dd className={styles.detail}>{query.data.sha256}</dd>
      </dl>
    </Panel>
  );
}

function Detail({
  domainId,
  campaignId,
}: {
  readonly domainId: string;
  readonly campaignId: string;
}): ReactElement {
  const styles = useStyles();
  const access = useDerivedAccess();
  const campaign = useCampaign({ domainId, campaignId });
  const obligations = useObligations({ domainId, mine: false, campaignId });
  if (campaign.isError) {
    return (
      <AttestationProblem
        error={campaign.error}
        title={STRINGS.loadFailed}
        onRetry={() => void campaign.refetch()}
      />
    );
  }
  if (campaign.isPending) {
    return (
      <div aria-busy="true">
        <LoadingState label={STRINGS.loading} rows={3} />
      </div>
    );
  }
  const c = campaign.data;
  const canManage = access.permissions.has("attestation.manage");
  const items = obligations.data?.items ?? [];
  const counts = new Map<string, number>();
  for (const i of items) counts.set(i.status, (counts.get(i.status) ?? 0) + 1);
  const rows = [...items].sort(
    (a, b) => (ORDER[a.status] ?? 9) - (ORDER[b.status] ?? 9) || a.due_at.localeCompare(b.due_at),
  );
  const columns: readonly DataTableColumn<ObligationView>[] = [
    {
      key: "subject",
      header: STRINGS.columns.subject,
      minWidth: "260px",
      render: (i) => <EntityName id={i.subject_id} />,
    },
    { key: "cycle", header: STRINGS.columns.cycle, render: (i) => String(i.cycle) },
    { key: "due", header: STRINGS.columns.due, render: (i) => i.due_at },
    {
      key: "status",
      header: STRINGS.columns.status,
      render: (i) => <StatusText status={i.status} />,
    },
    {
      key: "statement",
      header: STRINGS.columns.statement,
      render: (i) => (i.statement_code === null ? "" : labelOf(STATEMENT_LABELS, i.statement_code)),
    },
  ];
  return (
    <div className={styles.stack} data-testid="campaign-detail">
      <Panel title={c.title} landmark="region">
        <dl className={styles.facts}>
          <dt className={styles.term}>{STRINGS.facts.kind}</dt>
          <dd className={styles.detail}>{labelOf(KIND_LABELS, c.attestation_kind)}</dd>
          <dt className={styles.term}>{STRINGS.facts.status}</dt>
          <dd className={styles.detail}>
            <StatusText status={c.status} />
          </dd>
          <dt className={styles.term}>{STRINGS.facts.first}</dt>
          <dd className={styles.detail}>{c.first_due_at}</dd>
          <dt className={styles.term}>{STRINGS.facts.cadence}</dt>
          <dd className={styles.detail}>
            {c.cadence_days === null ? STRINGS.noCadence : STRINGS.everyDays(c.cadence_days)}
          </dd>
          <dt className={styles.term}>{STRINGS.facts.reminders}</dt>
          <dd className={styles.detail}>{STRINGS.daysBefore(c.reminder_offsets_days)}</dd>
          <dt className={styles.term}>{STRINGS.facts.escalation}</dt>
          <dd className={styles.detail}>{STRINGS.daysAfter(c.escalation_days)}</dd>
        </dl>
        {canManage ? null : <p className={styles.muted}>{STRINGS.readOnly}</p>}
        <Controls campaign={c} canManage={canManage} />
      </Panel>
      <Panel title={STRINGS.countsTitle} landmark="region">
        <p className={styles.counts} data-testid="status-counts">
          {["overdue", "pending", "attested", "waived"].map((s) => (
            <span key={s}>
              {`${labelOf({ overdue: "Overdue", pending: "Pending", attested: "Attested", waived: "Waived" }, s)}: ${String(counts.get(s) ?? 0)}`}
            </span>
          ))}
        </p>
        {obligations.isSuccess && rows.length === 0 ? (
          <EmptyStateWithNext
            testId="empty-state"
            title={STRINGS.obligationsEmpty}
            nextText={STRINGS.campaignsEmptyNext}
          />
        ) : (
          <DataTable
            label={STRINGS.obligationsTableLabel}
            columns={columns}
            rows={rows}
            getRowId={(i) => i.attestation_id}
            getRowProps={() => ({ "data-testid": "obligation-row" })}
          />
        )}
      </Panel>
      <Evidence domainId={domainId} campaignId={campaignId} />
      <p className={styles.muted}>
        <Link to={`/${CAMPAIGNS_ROUTE}`} className={styles.link}>
          {STRINGS.back}
        </Link>
      </p>
    </div>
  );
}

/** One campaign: schedule, the state of each obligation (overdue first) and its evidence record. */
export function CampaignDetailPage(): ReactElement {
  const [params] = useSearchParams();
  const campaignId = params.get(CAMPAIGN_PARAM) ?? "";
  const domainId = params.get("domain_id") ?? "";
  return (
    <PageTemplate
      title={STRINGS.detailTitle}
      summary={STRINGS.detailSummary}
      data-testid="campaign-detail-page"
    >
      {campaignId === "" || domainId === "" ? (
        <EmptyStateWithNext
          testId="empty-state"
          title={STRINGS.missingCampaign}
          nextText={STRINGS.back}
        />
      ) : (
        <Detail key={campaignId} domainId={domainId} campaignId={campaignId} />
      )}
    </PageTemplate>
  );
}
