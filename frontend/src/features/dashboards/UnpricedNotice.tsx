import { Text, makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { Link } from "react-router";
import { ADMIN_PRICING_ROUTE } from "../admin/sources/apiPaths";
import { useIsAdmin } from "../source-status/hooks";
import { STRINGS } from "./strings";

const useStyles = makeStyles({
  root: {
    display: "flex",
    flexDirection: "column",
    alignItems: "flex-start",
    rowGap: tokens.spacingVerticalXXS,
    minWidth: 0,
  },
  link: {
    display: "inline-block",
    minHeight: "24px",
    color: tokens.colorBrandForegroundLink,
  },
});

/** Calls without a price. Administrators get the link to the price sheets; others are told to ask. */
export function UnpricedNotice(): ReactElement {
  const styles = useStyles();
  const isAdmin = useIsAdmin();
  return (
    <div className={styles.root} role="note" aria-label={STRINGS.unpricedTitle}>
      <Text weight="semibold">{STRINGS.unpricedTitle}</Text>
      <Text size={200}>{STRINGS.unpricedBody}</Text>
      {isAdmin ? (
        <Link className={styles.link} to={`/${ADMIN_PRICING_ROUTE}`}>
          {STRINGS.setPrices}
        </Link>
      ) : (
        <Text size={200}>{STRINGS.askAdminPrices}</Text>
      )}
    </div>
  );
}
