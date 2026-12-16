import { Button, Dropdown, Label, Option, makeStyles, tokens } from "@fluentui/react-components";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type ReactElement } from "react";
import { ForbiddenError } from "../api/index.js";
import { humanizeId } from "../design-system";
import {
  NO_DOMAINS_MESSAGE,
  domainLabel,
  domainSecondaryText,
  useDomainData,
  useSelectedDomain,
  type DomainEntry,
} from "./domain";

const useStyles = makeStyles({
  message: { color: tokens.colorNeutralForeground2, fontSize: tokens.fontSizeBase300 },
  row: { display: "flex", alignItems: "center", columnGap: tokens.spacingHorizontalS },
  dropdown: { minWidth: "260px" },
  option: { display: "flex", flexDirection: "column", minWidth: 0 },
  optionId: {
    fontFamily: tokens.fontFamilyMonospace,
    fontSize: tokens.fontSizeBase200,
    color: tokens.colorNeutralForeground2,
    overflowWrap: "anywhere",
  },
});

/** The closed control's text: a readable name, never the bare canonical id (PRP-142). */
function labelFor(domains: readonly DomainEntry[], domainId: string): string {
  const match = domains.find((d) => d.domain_id === domainId);
  return match === undefined ? humanizeId(domainId) : domainLabel(match);
}

/**
 * The domain in the URL when it is not one the caller may read AND the API has refused a request
 * while it was selected (a stale link or bookmark); otherwise null. The refusal is the evidence:
 * a domain that is merely absent from the list is not reported.
 */
function useRefusedUrlDomain(domainId: string, listed: boolean, ready: boolean): string | null {
  const queryClient = useQueryClient();
  const [refused, setRefused] = useState<string | null>(null);
  const current = useRef({ domainId, watch: false });
  const watch = ready && !listed && domainId !== "";
  useEffect(() => {
    current.current = { domainId, watch };
  }, [domainId, watch]);
  useEffect(() => {
    if (!watch) return undefined;
    const cache = queryClient.getQueryCache();
    const seen = cache.getAll().some((q) => q.state.error instanceof ForbiddenError);
    if (seen) setRefused(domainId);
    return cache.subscribe((event) => {
      if (event.type !== "updated" || event.action.type !== "error") return;
      if (!(event.action.error instanceof ForbiddenError)) return;
      if (current.current.watch) setRefused(current.current.domainId);
    });
  }, [queryClient, watch, domainId]);
  return watch && refused === domainId ? refused : null;
}

/**
 * Header control listing the caller's readable domains. Choosing one writes `?domain_id=` on the
 * current page (and the nav links follow). Renders nothing when no domain provider is mounted.
 */
export function DomainSwitcher(): ReactElement | null {
  const styles = useStyles();
  const data = useDomainData();
  const controlId = useId();
  const { domainId, domains, setDomain } = useSelectedDomain();
  const listed = domains.some((d) => d.domain_id === domainId);
  const refused = useRefusedUrlDomain(domainId, listed, data?.status === "ready");

  if (data === null) return null;
  // 403 and a 200 with no items both mean "nothing assigned"; no domain is invented.
  if (data.status === "forbidden" || (data.status === "ready" && domains.length === 0)) {
    return (
      <span role="status" className={styles.message}>
        {NO_DOMAINS_MESSAGE}
      </span>
    );
  }
  if (data.status === "error") {
    return (
      <span role="status" className={styles.message}>
        Domains could not be loaded
      </span>
    );
  }
  const loading = data.status === "loading";
  const inList = listed;
  const fallback = data.defaultDomainId;

  return (
    <div className={styles.row}>
      <Label htmlFor={controlId}>Domain</Label>
      <Dropdown
        id={controlId}
        className={styles.dropdown}
        disabled={loading}
        placeholder={loading ? "Loading domains..." : "Select a domain"}
        value={domainId === "" ? "" : labelFor(domains, domainId)}
        selectedOptions={inList ? [domainId] : []}
        onOptionSelect={(_event, option) => {
          if (option.optionValue !== undefined) setDomain(option.optionValue);
        }}
      >
        {domains.map((d) => (
          <Option key={d.domain_id} value={d.domain_id} text={domainLabel(d)}>
            <span className={styles.option}>
              <span>{domainLabel(d)}</span>
              <span className={styles.optionId} data-slot="entity-id">
                {domainSecondaryText(d)}
              </span>
            </span>
          </Option>
        ))}
      </Dropdown>
      {refused !== null && fallback !== undefined ? (
        <span role="status" className={styles.message} data-testid="domain-refused-note">
          You do not have access to {humanizeId(refused)}.{" "}
          <Button
            size="small"
            appearance="primary"
            onClick={() => {
              setDomain(fallback);
            }}
          >
            Switch to {labelFor(domains, fallback)}
          </Button>
        </span>
      ) : null}
    </div>
  );
}
