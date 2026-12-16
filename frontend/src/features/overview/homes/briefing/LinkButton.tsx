import { Button } from "@fluentui/react-components";
import type { ReactElement, ReactNode } from "react";
import { useHref, useLinkClickHandler } from "react-router";

/**
 * A Fluent button that is a real link (open in a new tab, copy the address) and navigates
 * client-side on a plain click. The decision and first-run buttons are all links (clarification 7):
 * they open the existing page that does the work and write nothing themselves.
 */
export function LinkButton({
  to,
  appearance = "secondary",
  children,
  testId,
}: {
  readonly to: string;
  readonly appearance?: "primary" | "secondary";
  readonly children: ReactNode;
  readonly testId?: string;
}): ReactElement {
  const href = useHref(to);
  const handleClick = useLinkClickHandler<HTMLAnchorElement>(to);
  return (
    <Button as="a" href={href} appearance={appearance} onClick={handleClick} data-testid={testId}>
      {children}
    </Button>
  );
}
