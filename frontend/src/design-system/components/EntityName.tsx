import { makeStyles, tokens } from "@fluentui/react-components";
import type { ReactElement } from "react";
import { humanizeId } from "./humanizeId";

/**
 * PRP-142 placeholder created by item 1 so the barrel never changes; item 2 owns this file and
 * adds the copy control and the layout variants. The name comes first; the canonical id is shown
 * second, in monospace, inside `data-slot="entity-id"`.
 */
export interface EntityNameProps {
  /** Catalog name; a readable name is derived from the id when it is missing. */
  readonly name?: string | null | undefined;
  readonly id: string;
  /** Entity kind, for the accessible description (for example "agent"). */
  readonly kind?: string | undefined;
}

const useStyles = makeStyles({
  root: { display: "inline-flex", flexDirection: "column", minWidth: 0 },
  id: {
    fontFamily: tokens.fontFamilyMonospace,
    fontSize: tokens.fontSizeBase200,
    color: tokens.colorNeutralForeground2,
    overflowWrap: "anywhere",
  },
});

export function EntityName({ name, id, kind }: EntityNameProps): ReactElement {
  const styles = useStyles();
  const label = name !== undefined && name !== null && name.trim() !== "" ? name : humanizeId(id);
  return (
    <span className={styles.root} data-entity-kind={kind}>
      <span>{label}</span>
      <span className={styles.id} data-slot="entity-id">
        {id}
      </span>
    </span>
  );
}
