import { Button, Field, Input, Textarea, makeStyles, tokens } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Link, useSearchParams } from "react-router";
import { useDerivedAccess } from "../../app/derivedAccess";
import { EmptyStateWithNext, LoadingState, PageTemplate, Panel } from "../../design-system";
import { entityHref } from "../catalog/paths";
import {
  useAssignIncident,
  useCommentIncident,
  useIncident,
  useMoveIncident,
  type IncidentMove,
} from "./data";
import { IncidentProblem, Person, SeverityText, StatusText, WriteError } from "./parts";
import { INCIDENTS_ROUTE, INCIDENT_PARAM, incidentHref, mapHref } from "./paths";
import { ENTRY_LABELS, LINK_LABELS, STATUS_LABELS, STRINGS, labelOf } from "./strings";
import { TicketPanel } from "./ticketing/TicketPanel";
import type { IncidentDetailView, TimelineEntryView } from "./types";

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
  list: { margin: 0, paddingInlineStart: tokens.spacingHorizontalL },
  actions: { display: "flex", flexWrap: "wrap", gap: tokens.spacingHorizontalS },
  form: { display: "grid", rowGap: tokens.spacingVerticalS, maxWidth: "640px" },
  note: { whiteSpace: "pre-wrap", overflowWrap: "anywhere", margin: 0 },
  link: {
    color: tokens.colorBrandForegroundLink,
    textDecorationLine: "none",
    ":hover": { textDecorationLine: "underline" },
  },
  muted: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase200, margin: 0 },
});

const MOVES: Readonly<Record<string, readonly IncidentMove[]>> = {
  open: ["acknowledge", "resolve"],
  acknowledged: ["resolve"],
  mitigated: ["resolve"],
  resolved: ["reopen"],
  closed: [],
};

const MOVE_LABELS: Readonly<Record<IncidentMove, string>> = {
  acknowledge: STRINGS.acknowledge,
  resolve: STRINGS.resolve,
  reopen: STRINGS.reopen,
};

function entryText(entry: TimelineEntryView): string {
  const kind = labelOf(ENTRY_LABELS, entry.entry_kind);
  if (entry.entry_kind === "status_changed" && entry.status_from && entry.status_to) {
    return `${kind}: ${STRINGS.statusChange(
      labelOf(STATUS_LABELS, entry.status_from),
      labelOf(STATUS_LABELS, entry.status_to),
    )}`;
  }
  if (entry.repeat_count !== null) return `${kind}: ${STRINGS.repeatCount(entry.repeat_count)}`;
  return kind;
}

function Actions({ incident }: { readonly incident: IncidentDetailView }): ReactElement {
  const styles = useStyles();
  const move = useMoveIncident();
  const assign = useAssignIncident();
  const comment = useCommentIncident();
  const [owner, setOwner] = useState("");
  const [text, setText] = useState("");
  const active = !["resolved", "closed"].includes(incident.status);
  const base = { incidentId: incident.incident_id, etag: incident.etag };
  const run = async (action: () => Promise<unknown>, reset?: () => void): Promise<void> => {
    try {
      await action();
      reset?.();
    } catch {
      // Shown by WriteError from the mutation state.
    }
  };
  return (
    <Panel title={STRINGS.actionsTitle} landmark="region">
      <div className={styles.stack}>
        <div className={styles.actions}>
          {(MOVES[incident.status] ?? []).map((m) => (
            <Button
              key={m}
              appearance={m === "resolve" ? "primary" : "secondary"}
              disabled={move.isPending}
              data-testid={`incident-${m}`}
              onClick={() => void run(() => move.mutateAsync({ ...base, move: m }))}
            >
              {MOVE_LABELS[m]}
            </Button>
          ))}
        </div>
        <WriteError error={move.error} />
        {active ? (
          <form
            className={styles.form}
            data-testid="assign-form"
            onSubmit={(e) => {
              e.preventDefault();
              void run(
                () => assign.mutateAsync({ ...base, ownerId: owner.trim() }),
                () => setOwner(""),
              );
            }}
          >
            <Field label={STRINGS.assignLabel} hint={STRINGS.assignHint}>
              <Input value={owner} onChange={(_e, d) => setOwner(d.value)} />
            </Field>
            <WriteError error={assign.error} />
            <div>
              <Button type="submit" disabled={owner.trim() === "" || assign.isPending}>
                {assign.isPending ? STRINGS.working : STRINGS.assign}
              </Button>
            </div>
          </form>
        ) : null}
        {active ? (
          <form
            className={styles.form}
            data-testid="comment-form"
            onSubmit={(e) => {
              e.preventDefault();
              void run(
                () => comment.mutateAsync({ ...base, text: text.trim() }),
                () => setText(""),
              );
            }}
          >
            <Field label={STRINGS.commentLabel}>
              <Textarea
                value={text}
                maxLength={2000}
                resize="vertical"
                onChange={(_e, d) => setText(d.value)}
              />
            </Field>
            <WriteError error={comment.error} />
            <div>
              <Button type="submit" disabled={text.trim() === "" || comment.isPending}>
                {comment.isPending ? STRINGS.working : STRINGS.comment}
              </Button>
            </div>
          </form>
        ) : null}
      </div>
    </Panel>
  );
}

function Detail({ incidentId }: { readonly incidentId: string }): ReactElement {
  const styles = useStyles();
  const access = useDerivedAccess();
  const canManage = access.permissions.has("incident.manage");
  const query = useIncident({ incidentId });
  if (query.isError) {
    return (
      <IncidentProblem
        error={query.error}
        title={STRINGS.loadFailed}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (query.isPending) {
    return (
      <div aria-busy="true">
        <LoadingState label={STRINGS.loading} rows={4} />
      </div>
    );
  }
  const i = query.data;
  return (
    <div className={styles.stack} data-testid="incident-detail">
      <Panel title={i.title} landmark="region">
        <dl className={styles.facts}>
          <dt className={styles.term}>{STRINGS.fields.status}</dt>
          <dd className={styles.detail} data-testid="incident-status">
            <StatusText status={i.status} />
          </dd>
          <dt className={styles.term}>{STRINGS.fields.severity}</dt>
          <dd className={styles.detail}>
            <SeverityText severity={i.severity} />
          </dd>
          <dt className={styles.term}>{STRINGS.fields.owner}</dt>
          <dd className={styles.detail}>
            <Person id={i.owner_id} />
          </dd>
          <dt className={styles.term}>{STRINGS.fields.rule}</dt>
          <dd className={styles.detail}>
            <span data-slot="entity-id">{i.alert_rule_id ?? ""}</span>
          </dd>
          <dt className={styles.term}>{STRINGS.fields.subject}</dt>
          <dd className={styles.detail}>
            <span data-slot="entity-id">{i.subject_id ?? ""}</span>
          </dd>
          <dt className={styles.term}>{STRINGS.fields.domain}</dt>
          <dd className={styles.detail}>
            <span data-slot="entity-id">{i.domain_id}</span>
          </dd>
          <dt className={styles.term}>{STRINGS.fields.opened}</dt>
          <dd className={styles.detail}>{i.opened_at}</dd>
          <dt className={styles.term}>{STRINGS.fields.lastSignal}</dt>
          <dd className={styles.detail}>{i.last_signal_at}</dd>
          <dt className={styles.term}>{STRINGS.fields.signals}</dt>
          <dd className={styles.detail}>{String(i.signal_count)}</dd>
          {i.previous_incident_id !== null ? (
            <>
              <dt className={styles.term}>{STRINGS.fields.previous}</dt>
              <dd className={styles.detail}>
                <Link
                  className={styles.link}
                  to={incidentHref(i.previous_incident_id, i.domain_id)}
                >
                  <span data-slot="entity-id">{i.previous_incident_id}</span>
                </Link>
              </dd>
            </>
          ) : null}
        </dl>
      </Panel>
      <Panel title={STRINGS.evidenceTitle} landmark="region">
        {i.links.length === 0 ? (
          <p className={styles.muted}>{STRINGS.evidenceEmpty}</p>
        ) : (
          <ul className={styles.list} data-testid="incident-evidence">
            {i.links.map((link) => (
              <li key={`${link.link_kind}:${link.ref}`}>
                {labelOf(LINK_LABELS, link.link_kind)}:{" "}
                <code data-slot="entity-id">{link.ref}</code>
              </li>
            ))}
          </ul>
        )}
        <h3>{STRINGS.affectedTitle}</h3>
        <ul className={styles.list} data-testid="incident-affected">
          {i.affected_entity_ids.map((entity) => (
            <li key={entity}>
              <Link className={styles.link} to={entityHref(entity)}>
                <span data-slot="entity-id">{entity}</span>
              </Link>
            </li>
          ))}
        </ul>
        <p>
          <Link className={styles.link} to={mapHref(i.domain_id)} data-testid="incident-map-link">
            {STRINGS.openMap}
          </Link>
        </p>
      </Panel>
      <Panel title={STRINGS.ticketsTitle} landmark="region">
        {i.ticket_refs.length === 0 ? (
          <p className={styles.muted}>{STRINGS.ticketsEmpty}</p>
        ) : (
          <ul className={styles.list}>
            {i.ticket_refs.map((t) => (
              <li key={`${t.system}:${t.ticket_key}`}>
                {t.system} {t.ticket_key}
              </li>
            ))}
          </ul>
        )}
      </Panel>
      {canManage ? <TicketPanel incident={i} /> : null}
      {canManage ? <Actions incident={i} /> : <p className={styles.muted}>{STRINGS.readOnly}</p>}
      <Panel title={STRINGS.timelineTitle} landmark="region">
        <ol className={styles.list} data-testid="incident-timeline">
          {i.timeline.map((entry) => (
            <li key={entry.entry_id} data-testid="timeline-entry">
              <span>
                {entry.at} {entryText(entry)}
              </span>
              {entry.actor_id !== null ? (
                <>
                  {" "}
                  <Person id={entry.actor_id} />
                </>
              ) : null}
              {entry.note !== "" ? <p className={styles.note}>{entry.note}</p> : null}
            </li>
          ))}
        </ol>
      </Panel>
    </div>
  );
}

/** One incident: evidence links, owner, status actions and the timeline. */
export function IncidentDetailPage(): ReactElement {
  const styles = useStyles();
  const [params] = useSearchParams();
  const incidentId = params.get(INCIDENT_PARAM) ?? "";
  return (
    <PageTemplate
      title={STRINGS.detailTitle}
      summary={STRINGS.detailSummary}
      data-testid="incident-detail-page"
    >
      <p className={styles.muted}>
        <Link className={styles.link} to={`/${INCIDENTS_ROUTE}`}>
          {STRINGS.back}
        </Link>
      </p>
      {incidentId === "" ? (
        <EmptyStateWithNext
          testId="incident-missing"
          title={STRINGS.missingId}
          nextText={STRINGS.back}
        />
      ) : (
        <Detail key={incidentId} incidentId={incidentId} />
      )}
    </PageTemplate>
  );
}
