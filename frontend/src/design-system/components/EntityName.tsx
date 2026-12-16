import { Button, makeStyles, tokens } from "@fluentui/react-components";
import { useEffect, useRef, useState, type ReactElement } from "react";
import { humanizeId } from "./humanizeId";
import { useLayoutPresentation } from "./useLayoutPresentation";

/**
 * An entity shown by its name; the canonical id is secondary: monospace, inside
 * `data-slot="entity-id"`, with a copy control. PRP-142 rule: no visible text outside that slot
 * matches a canonical id (`<cloud>:<customer>:<deployment>:...`).
 */
export interface EntityNameProps {
  /** Catalog name; a readable name is derived from the id when it is missing or equals the id. */
  readonly name?: string | null | undefined;
  readonly id: string;
  /** Entity kind, for the accessible name of the copy control (for example "agent"). */
  readonly kind?: string | undefined;
}

const useStyles = makeStyles({
  root: { display: "inline-flex", flexDirection: "column", minWidth: 0 },
  name: { overflowWrap: "anywhere" },
  idRow: {
    display: "inline-flex",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalXS,
    minWidth: 0,
  },
  id: {
    fontFamily: tokens.fontFamilyMonospace,
    fontSize: tokens.fontSizeBase200,
    color: tokens.colorNeutralForeground2,
    overflowWrap: "anywhere",
  },
  copy: { minWidth: "24px", minHeight: "24px" },
  hidden: {
    position: "absolute",
    width: "1px",
    height: "1px",
    overflow: "hidden",
    clipPath: "inset(50%)",
    whiteSpace: "nowrap",
  },
});

function CopyGlyph(): ReactElement {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <rect
        x="5.5"
        y="5.5"
        width="8"
        height="8"
        rx="1.5"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M10.5 3.5v-.5a1.5 1.5 0 00-1.5-1.5H4A1.5 1.5 0 002.5 3v5A1.5 1.5 0 004 9.5h.5"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}

const COPIED_MS = 2000;

export function EntityName({ name, id, kind }: EntityNameProps): ReactElement {
  const styles = useStyles();
  const { monoFamily } = useLayoutPresentation();
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(
    () => () => {
      if (timer.current !== undefined) clearTimeout(timer.current);
    },
    [],
  );
  const trimmed = name === undefined || name === null ? "" : name.trim();
  const label = trimmed === "" || trimmed === id.trim() ? humanizeId(id) : trimmed;
  const copyLabel = `Copy ${kind === undefined ? "" : `${kind} `}id of ${label}`;
  const copy = (): void => {
    const clipboard = typeof navigator === "undefined" ? undefined : navigator.clipboard;
    // The Clipboard API is absent on insecure origins and can throw synchronously (permissions
    // policy, a locked-down browser): the copy control then does nothing instead of crashing.
    if (clipboard === undefined || typeof clipboard.writeText !== "function") return;
    let written: Promise<void>;
    try {
      written = Promise.resolve(clipboard.writeText(id));
    } catch {
      setCopied(false);
      return;
    }
    void written.then(
      () => {
        setCopied(true);
        if (timer.current !== undefined) clearTimeout(timer.current);
        timer.current = setTimeout(() => {
          setCopied(false);
        }, COPIED_MS);
      },
      () => {
        setCopied(false);
      },
    );
  };
  return (
    <span className={styles.root} data-entity-kind={kind}>
      <span className={styles.name} data-slot="entity-name">
        {label}
      </span>
      <span className={styles.idRow}>
        <span
          className={styles.id}
          style={monoFamily === undefined ? undefined : { fontFamily: monoFamily }}
          data-slot="entity-id"
        >
          {id}
        </span>
        <Button
          appearance="subtle"
          size="small"
          className={styles.copy}
          aria-label={copyLabel}
          title={copyLabel}
          icon={<CopyGlyph />}
          onClick={copy}
        />
        <span role="status" className={styles.hidden}>
          {copied ? "Copied" : ""}
        </span>
      </span>
    </span>
  );
}
