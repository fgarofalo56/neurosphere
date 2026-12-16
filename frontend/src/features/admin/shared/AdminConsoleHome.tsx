import type { ReactElement } from "react";
import { Link } from "react-router";
import { LoadingState, PageTemplate, Panel } from "../../../design-system";
import { ADMIN_AREA_GROUPS } from "./areas";
import { useVisibleAreas } from "./useVisibleAreas";
import { ADMIN_STRINGS } from "./strings";
import { checklistCounts, restartCount, useChecklist, useSettings } from "./systemHooks";

/**
 * The admin landing page: a grouped list of the admin areas the caller may see, each with one line
 * saying what it is for (the section list that replaced the old row of text links), plus the
 * first-run checklist and restart-required summaries. A summary that cannot be read says so; it
 * is never zero, and while the read is pending a skeleton shows.
 */
export function AdminConsoleHome({ title }: { readonly title: string }): ReactElement {
  const areas = useVisibleAreas();
  const checklist = useChecklist({});
  const settings = useSettings({});
  const counts = checklist.isSuccess ? checklistCounts(checklist.data) : undefined;
  const restarts = settings.isSuccess ? restartCount(settings.data) : undefined;

  return (
    <PageTemplate
      title={title}
      summary={ADMIN_STRINGS.consoleSummary}
      help={ADMIN_STRINGS.consoleHelp}
      layout="grid"
    >
      <Panel title={ADMIN_STRINGS.areasHeading}>
        <div data-testid="admin-areas">
          {ADMIN_AREA_GROUPS.map((group) => {
            const inGroup = areas.filter((a) => a.group === group.id);
            if (inGroup.length === 0) return null;
            return (
              <section
                key={group.id}
                aria-label={group.label}
                data-testid={`admin-group-${group.id}`}
              >
                <h3>{group.label}</h3>
                <ul>
                  {inGroup.map((area) => (
                    <li key={area.id}>
                      <Link to={area.to}>{area.label}</Link>: {area.description}
                    </li>
                  ))}
                </ul>
              </section>
            );
          })}
        </div>
      </Panel>
      <Panel title={ADMIN_STRINGS.checklistHeading}>
        {checklist.isPending ? (
          <LoadingState variant="inline" label={ADMIN_STRINGS.loading} />
        ) : (
          <p data-testid="checklist-summary">
            {counts === undefined
              ? ADMIN_STRINGS.summaryUnknown
              : ADMIN_STRINGS.checklistSummary(counts.done, counts.total)}
          </p>
        )}
      </Panel>
      <Panel title={ADMIN_STRINGS.restartHeading}>
        {settings.isPending ? (
          <LoadingState variant="inline" label={ADMIN_STRINGS.loading} />
        ) : (
          <p data-testid="restart-summary">
            {restarts === undefined
              ? ADMIN_STRINGS.summaryUnknown
              : ADMIN_STRINGS.restartCount(restarts)}
          </p>
        )}
      </Panel>
    </PageTemplate>
  );
}
