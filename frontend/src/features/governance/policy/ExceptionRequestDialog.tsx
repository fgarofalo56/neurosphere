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
  Input,
  Select,
  Textarea,
  makeStyles,
  tokens,
} from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { Link } from "react-router";
import type { ApiError } from "../../../api";
import { ErrorState } from "../../../design-system";
import { useRequestException } from "./data";
import { reviewItemHref } from "./paths";
import type { ExceptionRequestView } from "./types";
import {
  EXCEPTION_MAX_DAYS,
  JUSTIFICATION_MAX,
  REASON_CODES,
  VIOLATION_STRINGS,
} from "./violationStrings";

const S = VIOLATION_STRINGS.request;
const DAY_MS = 86_400_000;

const useStyles = makeStyles({
  form: { display: "flex", flexDirection: "column", rowGap: tokens.spacingVerticalM },
  muted: { margin: 0, color: tokens.colorNeutralForeground2 },
  link: {
    color: tokens.colorBrandForegroundLink,
    fontWeight: tokens.fontWeightSemibold,
  },
});

function utcDate(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}

/** First and last selectable expiry dates (UTC): tomorrow through today plus the maximum. */
export function expiryBounds(now: Date, maxDays: number): { min: string; max: string } {
  const today = Date.parse(`${utcDate(now.getTime())}T00:00:00Z`);
  return { min: utcDate(today + DAY_MS), max: utcDate(today + maxDays * DAY_MS) };
}

export interface ExceptionRequestDialogProps {
  readonly domainId: string;
  readonly violationId: string;
  /** Test seam for the clock. */
  readonly now?: (() => Date) | undefined;
}

interface Problems {
  readonly reason?: string;
  readonly justification?: string;
  readonly expiry?: string;
}

/** The server's own words, verbatim: `detail`, else its `reason`, else the problem title. */
function serverMessage(error: ApiError): string {
  const detail = error.problem?.detail;
  if (typeof detail === "string" && detail !== "") return detail;
  return error.problem?.reason ?? (error.message !== "" ? error.message : S.refusedFallback);
}

/**
 * Requests a policy exception. The request opens a HITL review item; this dialog has no
 * approve, reject or decide control, and it does not gate on role: the server decides and its
 * refusal text is shown as received.
 */
export function ExceptionRequestDialog({
  domainId,
  violationId,
  now = () => new Date(),
}: ExceptionRequestDialogProps): ReactElement {
  const styles = useStyles();
  const mutation = useRequestException();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [text, setText] = useState("");
  const [expiry, setExpiry] = useState("");
  const [attempted, setAttempted] = useState(false);
  const [result, setResult] = useState<ExceptionRequestView | null>(null);

  const bounds = expiryBounds(now(), EXCEPTION_MAX_DAYS);
  const problems: Problems = {
    ...(reason === "" ? { reason: S.reasonRequired } : {}),
    ...(text.trim() === ""
      ? { justification: S.justificationRequired }
      : text.length > JUSTIFICATION_MAX
        ? { justification: S.justificationTooLong }
        : {}),
    ...(expiry === ""
      ? { expiry: S.expiryRequired }
      : expiry < bounds.min
        ? { expiry: S.expiryPast }
        : expiry > bounds.max
          ? { expiry: S.expiryTooLate(EXCEPTION_MAX_DAYS) }
          : {}),
  };
  const valid = Object.keys(problems).length === 0;

  function reset(): void {
    setReason("");
    setText("");
    setExpiry("");
    setAttempted(false);
    setResult(null);
    mutation.reset();
  }

  function submit(): void {
    setAttempted(true);
    if (!valid) return;
    mutation.mutate(
      {
        domainId,
        violationId,
        body: {
          justification_code: reason,
          justification_text: text,
          expires_at: `${expiry}T00:00:00Z`,
        },
      },
      { onSuccess: (view) => setResult(view) },
    );
  }

  const shown = (key: keyof Problems): string | undefined =>
    attempted ? problems[key] : undefined;

  return (
    <Dialog
      open={open}
      onOpenChange={(_e, data) => {
        if (!data.open) reset();
        setOpen(data.open);
      }}
    >
      <DialogTrigger disableButtonEnhancement>
        <Button appearance="primary" data-testid="request-exception-open">
          {VIOLATION_STRINGS.detail.request}
        </Button>
      </DialogTrigger>
      <DialogSurface aria-describedby="exception-request-intro">
        <DialogBody>
          <DialogTitle>{S.title}</DialogTitle>
          <DialogContent>
            <div className={styles.form}>
              <p id="exception-request-intro" className={styles.muted}>
                {S.intro}
              </p>
              {result !== null ? (
                <div data-testid="exception-requested" role="status">
                  <strong>{S.requested}</strong>
                  <p className={styles.muted}>{S.requestedBody}</p>
                  <Link to={reviewItemHref(result.review_item_id)} className={styles.link}>
                    {S.viewReview}
                  </Link>
                </div>
              ) : (
                <form
                  noValidate
                  aria-label={S.title}
                  className={styles.form}
                  onSubmit={(e) => {
                    e.preventDefault();
                    submit();
                  }}
                >
                  <Field
                    label={S.reason}
                    required
                    validationState={shown("reason") !== undefined ? "error" : "none"}
                    validationMessage={shown("reason")}
                  >
                    <Select
                      value={reason}
                      data-testid="exception-reason"
                      onChange={(_e, d) => setReason(d.value)}
                    >
                      <option value="">{S.reasonPlaceholder}</option>
                      {REASON_CODES.map((r) => (
                        <option key={r.code} value={r.code}>
                          {r.label}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field
                    label={S.justification}
                    required
                    hint={S.counter(text.length)}
                    validationState={shown("justification") !== undefined ? "error" : "none"}
                    validationMessage={shown("justification")}
                  >
                    <Textarea
                      value={text}
                      resize="vertical"
                      data-testid="exception-justification"
                      onChange={(_e, d) => setText(d.value)}
                    />
                  </Field>
                  <Field
                    label={S.expiry}
                    required
                    hint={S.expiryHint(EXCEPTION_MAX_DAYS)}
                    validationState={shown("expiry") !== undefined ? "error" : "none"}
                    validationMessage={shown("expiry")}
                  >
                    <Input
                      type="date"
                      value={expiry}
                      min={bounds.min}
                      max={bounds.max}
                      data-testid="exception-expiry"
                      onChange={(_e, d) => setExpiry(d.value)}
                    />
                  </Field>
                  <div>
                    <Button
                      type="submit"
                      appearance="primary"
                      disabled={mutation.isPending}
                      data-testid="exception-submit"
                    >
                      {mutation.isPending ? S.sending : S.submit}
                    </Button>
                  </div>
                </form>
              )}
              {mutation.isError ? (
                <ErrorState
                  testId="exception-refused"
                  title={S.refusedFallback}
                  message={serverMessage(mutation.error)}
                  tone={mutation.error.status === 403 ? "warning" : "danger"}
                />
              ) : null}
            </div>
          </DialogContent>
          <DialogActions>
            <DialogTrigger disableButtonEnhancement>
              <Button appearance="secondary">{result !== null ? S.close : S.cancel}</Button>
            </DialogTrigger>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}
