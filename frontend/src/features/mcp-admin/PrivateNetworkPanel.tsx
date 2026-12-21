import {
  Button,
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
  DialogTrigger,
  Field,
  Textarea,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Panel, StatusPill, Timestamp } from "../../design-system";
import type { ApiError } from "../../api/index.js";
import { MutationError } from "./components";
import { useClearPrivateNetwork, useInvalidateMcpAdmin, useSetPrivateNetwork } from "./hooks";
import { STRINGS } from "./strings";
import type { ServerView } from "./types";

const S = STRINGS.privateNetwork;
export const MAX_PRIVATE_CIDRS = 8;

const V4_CIDR = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\/(\d{1,2})$/;
const V6_CIDR = /^([0-9A-Fa-f:]+)\/(\d{1,3})$/;

function looksLikeCidr(value: string): boolean {
  const v4 = V4_CIDR.exec(value);
  if (v4 !== null) {
    const octets = v4.slice(1, 5).map(Number);
    return octets.every((o) => o <= 255) && Number(v4[5]) <= 32;
  }
  const v6 = V6_CIDR.exec(value);
  if (v6 === null) return false;
  const colons = (v6[1] ?? "").split(":").length - 1;
  return colons >= 2 && Number(v6[2]) <= 128;
}

/**
 * Client-side shape check only (count, syntax, duplicates); the API is authoritative for the
 * ranges, the host and the switch, and refuses anything this lets through.
 */
export function checkCidrs(text: string): {
  readonly cidrs: readonly string[];
  readonly error: string | null;
} {
  const cidrs = text
    .split(/[\s,]+/)
    .map((part) => part.trim())
    .filter((part) => part !== "");
  if (cidrs.length === 0) return { cidrs, error: S.invalid.empty };
  if (cidrs.length > MAX_PRIVATE_CIDRS) return { cidrs, error: S.invalid.tooMany };
  const seen = new Set<string>();
  for (const cidr of cidrs) {
    if (!looksLikeCidr(cidr)) return { cidrs, error: S.invalid.format(cidr) };
    const key = cidr.toLowerCase();
    if (seen.has(key)) return { cidrs, error: S.invalid.duplicate(cidr) };
    seen.add(key);
  }
  return { cidrs, error: null };
}

function isIpLiteral(host: string): boolean {
  return /^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host.includes(":");
}

const useStyles = makeStyles({
  buttons: { display: "flex", flexWrap: "wrap", columnGap: tokens.spacingHorizontalS },
  list: { margin: 0, paddingLeft: tokens.spacingHorizontalL },
});

function CidrList({
  cidrs,
  testId,
}: {
  readonly cidrs: readonly string[];
  readonly testId: string;
}): ReactElement {
  const styles = useStyles();
  return (
    <ul className={styles.list} data-testid={testId}>
      {cidrs.map((cidr) => (
        <li key={cidr}>
          <code>{cidr}</code>
        </li>
      ))}
    </ul>
  );
}

function SetPrivateNetworkDialog({
  server,
  etag,
  disabled,
}: {
  readonly server: ServerView;
  readonly etag: string | null;
  readonly disabled: boolean;
}): ReactElement {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState<readonly string[] | null>(null);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const invalidate = useInvalidateMcpAdmin();
  const setOverride = useSetPrivateNetwork();

  const reset = (): void => {
    setText(server.private_network?.cidrs.join("\n") ?? "");
    setProblem(null);
    setConfirmed(null);
    setFailure(null);
  };

  const submit = async (): Promise<void> => {
    if (etag === null || confirmed === null) return;
    setFailure(null);
    try {
      await setOverride.mutateAsync({
        serverId: server.id,
        etag,
        host: server.host,
        cidrs: confirmed,
      });
    } catch (error) {
      setFailure(error as ApiError);
      return;
    }
    await invalidate();
    setOpen(false);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(_e, data) => {
        if (data.open) reset();
        setOpen(data.open);
      }}
    >
      <DialogTrigger disableButtonEnhancement>
        <Button data-testid="private-network-open" disabled={disabled}>
          {server.private_network === null ? S.open : S.change}
        </Button>
      </DialogTrigger>
      <DialogSurface>
        <DialogBody>
          <DialogTitle>{confirmed === null ? S.editTitle : S.confirmTitle}</DialogTitle>
          <DialogContent>
            {confirmed === null ? (
              <>
                <p>{S.editHelp}</p>
                <Field
                  label={S.cidrsInput}
                  validationMessage={problem ?? undefined}
                  validationState={problem === null ? "none" : "error"}
                >
                  <Textarea
                    value={text}
                    onChange={(_e, data) => {
                      setText(data.value);
                      setProblem(null);
                    }}
                    data-testid="private-network-cidrs-input"
                  />
                </Field>
              </>
            ) : (
              <section aria-label={S.confirmTitle} data-testid="private-network-confirm">
                <p>{S.confirmHelp}</p>
                <dl>
                  <dt>{S.hostLabel}</dt>
                  <dd>
                    <code data-testid="confirm-host">{server.host}</code>
                  </dd>
                  <dt>{S.cidrsLabel}</dt>
                  <dd>
                    <CidrList cidrs={confirmed} testId="confirm-cidrs" />
                  </dd>
                </dl>
                {failure !== null ? <MutationError error={failure} /> : null}
              </section>
            )}
          </DialogContent>
          <DialogActions>
            {confirmed === null ? (
              <Button
                appearance="primary"
                data-testid="private-network-review"
                onClick={() => {
                  const result = checkCidrs(text);
                  if (result.error !== null) {
                    setProblem(result.error);
                    return;
                  }
                  setConfirmed(result.cidrs);
                }}
              >
                {S.review}
              </Button>
            ) : (
              <>
                <Button
                  appearance="primary"
                  data-testid="private-network-confirm-set"
                  disabled={etag === null || setOverride.isPending}
                  onClick={() => void submit()}
                >
                  {S.confirm}
                </Button>
                <Button
                  onClick={() => {
                    setConfirmed(null);
                    setFailure(null);
                  }}
                >
                  {S.back}
                </Button>
              </>
            )}
            <DialogTrigger disableButtonEnhancement>
              <Button>{S.cancel}</Button>
            </DialogTrigger>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}

function ClearPrivateNetworkDialog({
  server,
  etag,
  cidrs,
}: {
  readonly server: ServerView;
  readonly etag: string | null;
  readonly cidrs: readonly string[];
}): ReactElement {
  const [open, setOpen] = useState(false);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const invalidate = useInvalidateMcpAdmin();
  const clear = useClearPrivateNetwork();

  const submit = async (): Promise<void> => {
    if (etag === null) return;
    setFailure(null);
    try {
      await clear.mutateAsync({ serverId: server.id, etag });
    } catch (error) {
      setFailure(error as ApiError);
      return;
    }
    await invalidate();
    setOpen(false);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(_e, data) => {
        setFailure(null);
        setOpen(data.open);
      }}
    >
      <DialogTrigger disableButtonEnhancement>
        <Button data-testid="private-network-clear-open">{S.clearOpen}</Button>
      </DialogTrigger>
      <DialogSurface>
        <DialogBody>
          <DialogTitle>{S.clearTitle}</DialogTitle>
          <DialogContent>
            <p>{S.clearHelp}</p>
            <dl>
              <dt>{S.hostLabel}</dt>
              <dd>
                <code data-testid="clear-host">{server.host}</code>
              </dd>
              <dt>{S.cidrsLabel}</dt>
              <dd>
                <CidrList cidrs={cidrs} testId="clear-cidrs" />
              </dd>
            </dl>
            {failure !== null ? <MutationError error={failure} /> : null}
          </DialogContent>
          <DialogActions>
            <Button
              appearance="primary"
              data-testid="private-network-confirm-clear"
              disabled={etag === null || clear.isPending}
              onClick={() => void submit()}
            >
              {S.clearConfirm}
            </Button>
            <DialogTrigger disableButtonEnhancement>
              <Button>{S.cancel}</Button>
            </DialogTrigger>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}

/**
 * ADR-0009 override of one server: what is stored, whether it is in effect, and set/clear with a
 * confirmation that shows the exact host and ranges. Set is disabled when the deployment switch is
 * off or the server is registered by IP address; clear always works.
 */
export function PrivateNetworkPanel({ server }: { readonly server: ServerView }): ReactElement {
  const styles = useStyles();
  const override = server.private_network;
  const ipLiteral = isIpLiteral(server.host);
  return (
    <Panel title={S.title} testId="private-network">
      <p>{S.intro}</p>
      {!server.private_network_enabled ? (
        <p role="note" data-testid="private-network-disabled">
          {S.disabled}
        </p>
      ) : null}
      {ipLiteral ? <p data-testid="private-network-ip-literal">{S.ipLiteral}</p> : null}
      {override === null ? (
        <p data-testid="private-network-none">{S.none}</p>
      ) : (
        <dl data-testid="private-network-override">
          <dt>{S.hostLabel}</dt>
          <dd>
            <code>{override.host}</code>
          </dd>
          <dt>{S.cidrsLabel}</dt>
          <dd>
            <CidrList cidrs={override.cidrs} testId="private-network-cidrs" />
          </dd>
          <dt>{S.setByLabel}</dt>
          <dd>{override.set_by}</dd>
          <dt>{S.setAtLabel}</dt>
          <dd>
            <Timestamp value={override.set_at} />
          </dd>
          <dt>{S.stateLabel}</dt>
          <dd data-testid="private-network-state">
            <StatusPill
              label={server.private_network_active ? S.active : S.inactive}
              tone={server.private_network_active ? "warning" : "neutral"}
            />
          </dd>
        </dl>
      )}
      <div className={styles.buttons}>
        <SetPrivateNetworkDialog
          server={server}
          etag={server.etag}
          disabled={!server.private_network_enabled || ipLiteral || server.etag === null}
        />
        {override !== null ? (
          <ClearPrivateNetworkDialog server={server} etag={server.etag} cidrs={override.cidrs} />
        ) : null}
      </div>
    </Panel>
  );
}
