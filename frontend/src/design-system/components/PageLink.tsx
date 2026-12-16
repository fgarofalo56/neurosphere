import { Link as FluentLink } from "@fluentui/react-components";
import type { ReactElement, ReactNode } from "react";
import { Link, useInRouterContext } from "react-router";

/** Keeps each link at least 24px tall so adjacent links meet the target-size rule. */
const LINK_TARGET = { display: "inline-block", minHeight: 24, padding: "4px 0" } as const;

export interface PageLinkProps {
  readonly to: string;
  readonly children: ReactNode;
  readonly testId?: string | undefined;
}

/**
 * Internal: a link to the next step. A router link inside the app; a plain Fluent link when
 * rendered outside a router (the theme gallery under axe). Not exported from the barrel.
 */
export function PageLink({ to, children, testId }: PageLinkProps): ReactElement {
  const inRouter = useInRouterContext();
  if (inRouter) {
    return (
      <Link to={to} style={LINK_TARGET} data-testid={testId}>
        {children}
      </Link>
    );
  }
  return (
    <FluentLink href={to} data-testid={testId}>
      {children}
    </FluentLink>
  );
}
