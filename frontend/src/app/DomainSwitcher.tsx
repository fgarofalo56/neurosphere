import { Dropdown, Label, Option, makeStyles, tokens } from "@fluentui/react-components";
import { useId, type ReactElement } from "react";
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
 * Header control listing the caller's readable domains. Choosing one writes `?domain_id=` on the
 * current page (and the nav links follow). Renders nothing when no domain provider is mounted.
 */
export function DomainSwitcher(): ReactElement | null {
  const styles = useStyles();
  const data = useDomainData();
  const controlId = useId();
  const { domainId, domains, setDomain } = useSelectedDomain();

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
  const inList = domains.some((d) => d.domain_id === domainId);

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
    </div>
  );
}
