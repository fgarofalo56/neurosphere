/**
 * "Create a ticket" panel on the incident detail page (PRP-133 item 6).
 *
 * Shown only to people who hold `incident.manage`. Nothing loads until "Create ticket" is
 * pressed; then the panel shows the ticket systems (GitHub Issues available or why not; ServiceNow
 * and Jira not built, with the reason from their verification file) and the EXACT ticket a request
 * would create, bound to a request key generated here, so the body shown is the body the approver
 * sees and the executor sends. "Request ticket" drafts a `ticket_create` action; it then follows the
 * standard action flow (validate, confirm, approval by someone else). A ticket request that
 * succeeded is recorded on the incident with "Record on incident".
 */
import { Button, Checkbox, makeStyles, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Link } from "react-router";
import { Panel } from "../../../design-system";
import { IncidentProblem, WriteError } from "../parts";
import type { IncidentDetailView } from "../types";
import {
  newTicketKey,
  useDraftTicket,
  useLinkTicket,
  useTicketPanel,
  type TicketPanelView,
} from "./data";
import { TICKET_STRINGS as S, reasonText } from "./strings";

/** The action detail page (same shape as the actions feature's link; no page import). */
function actionHref(domainId: string, intentId: string): string {
  const p = new URLSearchParams({ domain_id: domainId, intent_id: intentId });
  return `/actions/detail?${p.toString()}`;
}

const ENDED = new Set(["failed", "rolled_back", "expired"]);

const useStyles = makeStyles({
  stack: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  list: { margin: 0, paddingInlineStart: tokens.spacingHorizontalL },
  facts: {
    display: "grid",
    gridTemplateColumns: "max-content minmax(0, 1fr)",
    columnGap: tokens.spacingHorizontalL,
    rowGap: tokens.spacingVerticalXS,
    margin: 0,
  },
  term: { fontWeight: tokens.fontWeightSemibold },
  detail: { margin: 0, overflowWrap: "anywhere" },
  body: {
    whiteSpace: "pre-wrap",
    overflowWrap: "anywhere",
    margin: 0,
    padding: tokens.spacingHorizontalS,
    backgroundColor: tokens.colorNeutralBackground3,
    borderRadius: tokens.borderRadiusMedium,
  },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
  link: {
    color: tokens.colorBrandForegroundLink,
    textDecorationLine: "none",
    ":hover": { textDecorationLine: "underline" },
  },
});

function Systems({ panel }: { readonly panel: TicketPanelView }): ReactElement {
  const styles = useStyles();
  return (
    <ul className={styles.list} aria-label={S.systemsLabel} data-testid="ticket-systems">
      {panel.systems.map((s) => (
        <li key={s.system} data-testid={`ticket-system-${s.system}`}>
          {s.display_name}:{" "}
          {s.available ? S.available : s.status === "not_built" ? S.notBuilt : S.unavailable}
          {s.available || s.reason === null ? "" : ` (${reasonText(s.reason)})`}
        </li>
      ))}
    </ul>
  );
}

function Loaded({
  incident,
  panel,
  requestKey,
}: {
  readonly incident: IncidentDetailView;
  readonly panel: TicketPanelView;
  readonly requestKey: string;
}): ReactElement {
  const styles = useStyles();
  const draft = useDraftTicket();
  const link = useLinkTicket();
  const [allowAdditional, setAllowAdditional] = useState(false);
  const [requested, setRequested] = useState<string | null>(null);
  const preview = panel.preview;
  const already = panel.ticket_count > 0 || panel.intents.some((i) => !ENDED.has(i.state));
  const request = async (): Promise<void> => {
    try {
      const view = await draft.mutateAsync({
        incidentId: incident.incident_id,
        key: requestKey,
        allowAdditional,
      });
      setRequested(view.intent.intent.intent_id);
    } catch {
      // Shown by WriteError from the mutation state.
    }
  };
  const record = async (intentId: string): Promise<void> => {
    try {
      await link.mutateAsync({ incidentId: incident.incident_id, intentId, etag: incident.etag });
    } catch {
      // Shown by WriteError from the mutation state.
    }
  };
  return (
    <div className={styles.stack} data-testid="ticket-panel-loaded">
      <Systems panel={panel} />
      {preview === null ? (
        <p className={styles.muted} role="status" data-testid="ticket-no-preview">
          {S.noPreview} {reasonText(panel.preview_reason)}
        </p>
      ) : (
        <section aria-label={S.previewTitle} data-testid="ticket-preview">
          <h3>{S.previewTitle}</h3>
          <dl className={styles.facts}>
            <dt className={styles.term}>{S.repository}</dt>
            <dd className={styles.detail}>
              <span data-slot="entity-id">{preview.repository}</span>
            </dd>
            <dt className={styles.term}>{S.ticketTitle}</dt>
            <dd className={styles.detail} data-testid="ticket-preview-title">
              {preview.title}
            </dd>
            <dt className={styles.term}>{S.undo}</dt>
            <dd className={styles.detail}>{preview.undo}</dd>
          </dl>
          <h4>{S.body}</h4>
          <pre className={styles.body} data-testid="ticket-preview-body">
            {preview.body}
          </pre>
          {preview.entities_hidden > 0 ? (
            <p className={styles.muted}>{S.hidden(preview.entities_hidden)}</p>
          ) : null}
          {already ? (
            <Checkbox
              label={S.allowAdditional}
              checked={allowAdditional}
              onChange={(_e, d) => setAllowAdditional(d.checked === true)}
            />
          ) : null}
          <div>
            <Button
              appearance="primary"
              disabled={draft.isPending || requested !== null || (already && !allowAdditional)}
              data-testid="ticket-request"
              onClick={() => void request()}
            >
              {draft.isPending ? S.requesting : S.request}
            </Button>
          </div>
          <WriteError error={draft.error} />
        </section>
      )}
      {requested !== null ? (
        <p role="status" data-testid="ticket-requested">
          {S.requested}{" "}
          <Link className={styles.link} to={actionHref(incident.domain_id, requested)}>
            {S.openAction}
          </Link>
        </p>
      ) : null}
      {panel.intents.length === 0 ? null : (
        <section aria-label={S.intentsTitle}>
          <h3>{S.intentsTitle}</h3>
          <ul className={styles.list} data-testid="ticket-intents">
            {panel.intents.map((i) => (
              <li key={i.intent_id}>
                <Link className={styles.link} to={actionHref(incident.domain_id, i.intent_id)}>
                  <span data-slot="entity-id">{i.intent_id}</span>
                </Link>{" "}
                {i.state}
                {i.linked ? ` (${S.recorded})` : null}
                {i.state === "succeeded" && !i.linked ? (
                  <>
                    {" "}
                    <Button
                      size="small"
                      disabled={link.isPending}
                      data-testid={`ticket-record-${i.intent_id}`}
                      onClick={() => void record(i.intent_id)}
                    >
                      {S.record}
                    </Button>
                  </>
                ) : null}
              </li>
            ))}
          </ul>
          <WriteError error={link.error} />
        </section>
      )}
    </div>
  );
}

function Opened({ incident }: { readonly incident: IncidentDetailView }): ReactElement {
  const [requestKey] = useState(newTicketKey);
  const query = useTicketPanel({ incidentId: incident.incident_id, key: requestKey });
  if (query.isError) {
    return (
      <IncidentProblem
        error={query.error}
        title={S.loadFailed}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (query.isPending) {
    return (
      <p aria-busy="true" data-testid="ticket-loading">
        {S.loading}
      </p>
    );
  }
  return <Loaded incident={incident} panel={query.data} requestKey={requestKey} />;
}

/** Ticket links of the incident and, for managers, the governed "Create ticket" flow. */
export function TicketPanel({ incident }: { readonly incident: IncidentDetailView }): ReactElement {
  const styles = useStyles();
  const [open, setOpen] = useState(false);
  return (
    <Panel title={S.title} landmark="region">
      <div className={styles.stack} data-testid="ticket-panel">
        <p className={styles.muted}>{S.intro}</p>
        {incident.ticket_refs.length === 0 ? null : (
          <ul className={styles.list} aria-label={S.linksTitle} data-testid="ticket-links">
            {incident.ticket_refs.map((t) => (
              <li key={`${t.system}:${t.ticket_key}`}>
                <a className={styles.link} href={t.url} target="_blank" rel="noreferrer noopener">
                  <span data-slot="entity-id">{t.ticket_key}</span>
                </a>
              </li>
            ))}
          </ul>
        )}
        {open ? (
          <>
            <Opened incident={incident} />
            <div>
              <Button onClick={() => setOpen(false)}>{S.close}</Button>
            </div>
          </>
        ) : (
          <div>
            <Button data-testid="ticket-open" onClick={() => setOpen(true)}>
              {S.open}
            </Button>
          </div>
        )}
      </div>
    </Panel>
  );
}
