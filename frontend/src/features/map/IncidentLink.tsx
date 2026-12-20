import { makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { Link } from "react-router";
import { useOpenIncidentsFor } from "../incidents/data";
import { incidentHref } from "../incidents/paths";

/**
 * PRP-132 item 6: in the map's incident view, a link to the open incident of the failing node,
 * if there is one (``GET /api/v1/incidents?entity_id=``). Links only: no incident data is copied
 * into the map. A node with no open incident, an error or a caller who cannot read incidents
 * shows nothing.
 */
const useStyles = makeStyles({
  link: {
    color: tokens.colorBrandForegroundLink,
    fontWeight: tokens.fontWeightSemibold,
    textDecorationLine: "none",
    ":hover": { textDecorationLine: "underline" },
  },
});

export const INCIDENT_LINK_TEXT = "Open incident for this node";

export function IncidentLink({
  domainId,
  entityId,
}: {
  readonly domainId: string;
  readonly entityId: string;
}): ReactElement | null {
  const styles = useStyles();
  const query = useOpenIncidentsFor({ domainId, entityId });
  const first = query.data?.available === true ? query.data.items[0] : undefined;
  if (first === undefined) return null;
  return (
    <p data-testid="map-incident-link">
      <Link className={styles.link} to={incidentHref(first.incident_id, first.domain_id)}>
        {INCIDENT_LINK_TEXT}
      </Link>
    </p>
  );
}
