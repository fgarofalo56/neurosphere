import {
  Button,
  Skeleton,
  SkeletonItem,
  Text,
  makeStyles,
  mergeClasses,
  shorthands,
  tokens,
} from "@fluentui/react-components";
import type { ReactElement, ReactNode } from "react";
import { PageLink } from "./PageLink";

const useStyles = makeStyles({
  box: {
    display: "flex",
    flexDirection: "column",
    alignItems: "flex-start",
    rowGap: tokens.spacingVerticalS,
    padding: tokens.spacingHorizontalL,
    border: `${tokens.strokeWidthThin} dashed ${tokens.colorNeutralStroke1}`,
    borderRadius: tokens.borderRadiusMedium,
    color: tokens.colorNeutralForeground1,
  },
  error: {
    ...shorthands.borderStyle("solid"),
    ...shorthands.borderColor(tokens.colorStatusDangerBorder1),
    backgroundColor: tokens.colorStatusDangerBackground1,
  },
  warning: {
    ...shorthands.borderStyle("solid"),
    ...shorthands.borderColor(tokens.colorStatusWarningBorder1),
    backgroundColor: tokens.colorStatusWarningBackground1,
  },
  title: { fontWeight: tokens.fontWeightSemibold, overflowWrap: "anywhere" },
  skeleton: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalS },
  skeletonInline: { display: "inline-flex", width: "8rem", verticalAlign: "middle" },
  errorInline: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    columnGap: tokens.spacingHorizontalS,
    padding: tokens.spacingHorizontalS,
  },
});

export interface EmptyStateProps {
  readonly title: string;
  readonly description?: ReactNode;
  /** Optional call to action (a Fluent Button). */
  readonly action?: ReactNode;
  /** Rendered as `data-testid` on the root element. */
  readonly testId?: string;
}

/**
 * "Nothing here" panel without a required next step. Uses text, not a heading, so it never changes
 * the page outline.
 *
 * @deprecated PRP-142: every empty state names the next action. Use `EmptyStateWithNext`, where a
 * missing next step is a type error. Kept so existing callers compile unchanged.
 */
export function EmptyState({ title, description, action, testId }: EmptyStateProps): ReactElement {
  const styles = useStyles();
  return (
    <div className={styles.box} data-slot="empty-state" data-testid={testId}>
      <Text className={styles.title}>{title}</Text>
      {description === undefined ? null : <Text>{description}</Text>}
      {action}
    </div>
  );
}

/** A link to the next step: a router route and the words on the link. */
export interface EmptyStateNextLink {
  readonly label: string;
  readonly to: string;
}

interface EmptyStateWithNextBase {
  readonly title: string;
  readonly description?: ReactNode;
  /** Rendered as `data-testid` on the root element. */
  readonly testId?: string;
}

/**
 * Every empty state names the next action: a link (`next`) or, when the next step is not a
 * page (for example "Ask an administrator to connect a source"), plain words (`nextText`).
 * Giving neither, or both, is a type error.
 */
export type EmptyStateWithNextProps = EmptyStateWithNextBase &
  (
    | { readonly next: EmptyStateNextLink; readonly nextText?: never }
    | { readonly nextText: string; readonly next?: never }
  );

/** "Nothing here" panel that always says what to do next. Text, not a heading. */
export function EmptyStateWithNext({
  title,
  description,
  next,
  nextText,
  testId,
}: EmptyStateWithNextProps): ReactElement {
  const styles = useStyles();
  // An empty or blank `nextText` would render an empty paragraph that looks like a next step but
  // says nothing: render no next step at all (the layout-rules browser spec then fails loudly) and
  // warn in development.
  const hasNextText = next === undefined && nextText.trim() !== "";
  if (next === undefined && !hasNextText && import.meta.env.DEV) {
    console.warn(`EmptyStateWithNext "${title}": nextText is empty; name the next step.`);
  }
  return (
    <div className={styles.box} data-slot="empty-state" data-testid={testId}>
      <Text className={styles.title}>{title}</Text>
      {description === undefined ? null : <Text>{description}</Text>}
      {next === undefined ? (
        hasNextText ? (
          <Text data-slot="empty-next-text">{nextText}</Text>
        ) : null
      ) : (
        <span data-slot="empty-next">
          <PageLink to={next.to}>{next.label}</PageLink>
        </span>
      )}
    </div>
  );
}

export interface LoadingStateProps {
  /** Accessible name of the loading region. Defaults to "Loading". */
  readonly label?: string;
  /** Number of skeleton rows. Defaults to 3. */
  readonly rows?: number;
  /**
   * `rows` (default): a stack of lines. `card`: a title line above the rows, for a panel.
   * `inline`: one short line, for a status that is still loading (never "unavailable").
   */
  readonly variant?: "rows" | "card" | "inline";
  /** Rendered as `data-testid` on the root element. */
  readonly testId?: string;
}

/** Skeleton placeholder for content that is loading. */
export function LoadingState({
  label = "Loading",
  rows = 3,
  variant = "rows",
  testId,
}: LoadingStateProps): ReactElement {
  const styles = useStyles();
  const count = variant === "inline" ? 1 : Math.max(1, rows);
  return (
    <Skeleton
      aria-label={label}
      className={mergeClasses(styles.skeleton, variant === "inline" && styles.skeletonInline)}
      data-slot="loading-state"
      data-variant={variant === "rows" ? undefined : variant}
      data-testid={testId}
    >
      {variant === "card" ? <SkeletonItem size={24} style={{ width: "40%" }} /> : null}
      {Array.from({ length: count }, (_, i) => (
        <SkeletonItem key={i} size={16} />
      ))}
    </Skeleton>
  );
}

export interface ErrorStateProps {
  readonly title: string;
  readonly message?: ReactNode;
  /** When set, a "Try again" button calls it. */
  readonly onRetry?: () => void;
  /** Optional control row (e.g. a Fluent Button with its own label), shown after the message. */
  readonly action?: ReactNode;
  /** "warning" for a refused request (403) instead of the default failure look. */
  readonly tone?: "danger" | "warning";
  /** `panel` (default) is the stacked box; `inline` is one compact row for a small region. */
  readonly variant?: "panel" | "inline";
  /** Rendered as `data-testid` on the root element. */
  readonly testId?: string;
}

/** Error panel announced to assistive tech (`role="alert"`). */
export function ErrorState({
  title,
  message,
  onRetry,
  action,
  tone = "danger",
  variant = "panel",
  testId,
}: ErrorStateProps): ReactElement {
  const styles = useStyles();
  return (
    <div
      className={mergeClasses(
        styles.box,
        tone === "warning" ? styles.warning : styles.error,
        variant === "inline" && styles.errorInline,
      )}
      role="alert"
      data-slot="error-state"
      data-variant={variant === "panel" ? undefined : variant}
      data-testid={testId}
    >
      <Text className={styles.title}>{title}</Text>
      {message === undefined ? null : <Text>{message}</Text>}
      {onRetry === undefined ? null : <Button onClick={onRetry}>Try again</Button>}
      {action}
    </div>
  );
}
