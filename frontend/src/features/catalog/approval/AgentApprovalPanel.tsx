import { Button, Field, Input } from "@fluentui/react-components";
import { useRef, useState, type ReactElement } from "react";
import { useApiClient, type ApiError } from "../../../api/index.js";
import { useSelectedDomain } from "../../../app/domain";
import { DataTable, LoadingState, Panel, StatusPill } from "../../../design-system";
import { ActionWorkflow } from "../../actions/ActionWorkflow";
import {
  intentPath,
  useConfirmIntent,
  usePresentConfirmation,
  useValidateIntent,
} from "../../actions/hooks";
import type { ActionView } from "../../actions/types";
import { ChangeConfirmDialog } from "../../governed-change";
import { QueryProblem } from "../explorerParts";
import type { CatalogEntityView } from "../explorerTypes";
import { useApprovalStatus, useDraftApproval } from "./hooks";

const EFFECT = "NeuroSphere state change";

/** The server emits bounded registration metadata, never interaction contents. */
export function bindingModes(detail: string | null): string {
  if (detail === null) return "Not reported";
  try {
    const parsed: unknown = JSON.parse(detail);
    if (typeof parsed !== "object" || parsed === null) return "Not reported";
    const data = parsed as { mode?: unknown; matches?: unknown };
    const modes = Array.isArray(data.matches)
      ? data.matches.flatMap((match: unknown) => {
          if (typeof match !== "object" || match === null) return [];
          const mode = (match as { mode?: unknown }).mode;
          return mode === "audit" || mode === "enforce" ? [mode] : [];
        })
      : [];
    if (modes.length > 0) return [...new Set(modes)].join(", ");
    return data.mode === "audit" || data.mode === "enforce" ? data.mode : "Not reported";
  } catch {
    return "Not reported";
  }
}

export function AgentApprovalPanel({
  entity,
}: {
  readonly entity: CatalogEntityView;
}): ReactElement {
  const params = { domainId: entity.domain_id, entityId: entity.id };
  const client = useApiClient();
  const status = useApprovalStatus(params);
  const draft = useDraftApproval();
  const validate = useValidateIntent();
  const present = usePresentConfirmation();
  const confirm = useConfirmIntent();
  const { domains } = useSelectedDomain();
  const canPropose =
    domains
      .find((d) => d.domain_id === entity.domain_id)
      ?.permissions.includes("action.propose") === true;
  const [view, setView] = useState<ActionView | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [reasonCode, setReasonCode] = useState("policy_violation");
  const [evidenceId, setEvidenceId] = useState("");
  const triggerRef = useRef<HTMLElement | null>(null);
  const workflowRef = useRef<HTMLDivElement | null>(null);
  const [reconciling, setReconciling] = useState(false);
  const busy =
    reconciling || draft.isPending || validate.isPending || present.isPending || confirm.isPending;
  const current = view ?? status.data?.open_intent ?? null;
  const openIntent =
    current !== null &&
    ["drafted", "validated", "awaiting_confirmation", "awaiting_approval", "executing"].includes(
      current.intent.state,
    );

  // Drafting is read-only. Only the server-issued confirmation hash can confirm the exact intent.
  const prepare = async (operation: "submit" | "suspend"): Promise<void> => {
    setError(null);
    try {
      let next = await draft.mutateAsync({
        ...params,
        operation,
        idempotencyKey: crypto.randomUUID(),
        reasonCode,
        evidence: evidenceId.trim() === "" ? [] : [evidenceId.trim()],
      });
      setView(next);
      if (next.advisory) return;
      const vars = { domainId: entity.domain_id, intentId: next.intent.intent_id };
      next = await validate.mutateAsync(vars);
      setView(next);
      next = await present.mutateAsync(vars);
      setView(next);
      if (next.intent.state === "awaiting_confirmation") setDialogOpen(true);
    } catch (caught) {
      setError(caught as ApiError);
    }
  };
  const close = (): void => {
    setDialogOpen(false);
    // The original proposal trigger is disabled while this draft is open. Restore focus to
    // the resumable workflow instead, not to a disabled control.
    setTimeout(() => workflowRef.current?.focus(), 0);
  };
  const submit = async (): Promise<void> => {
    if (
      busy ||
      current === null ||
      current.intent.state !== "awaiting_confirmation" ||
      current.intent.confirmation_hash === null
    )
      return;
    setError(null);
    try {
      const next = await confirm.mutateAsync({
        domainId: entity.domain_id,
        intentId: current.intent.intent_id,
        confirmationHash: current.intent.confirmation_hash,
      });
      setView(next);
      setDialogOpen(false);
      await status.refetch();
      setTimeout(() => triggerRef.current?.focus(), 0);
    } catch (caught) {
      setError(caught as ApiError);
      // A rejected transition can already have persisted failed/expired. Read this exact
      // intent rather than retaining the pre-confirmation snapshot over refreshed status.
      setReconciling(true);
      try {
        setView(
          await client.get<ActionView>(intentPath(entity.domain_id, current.intent.intent_id)),
        );
      } catch (refreshError) {
        setError(refreshError as ApiError);
      } finally {
        await status.refetch();
        setReconciling(false);
      }
    }
  };

  return (
    <Panel title="Agent approval" testId="agent-approval-panel">
      <p>
        {EFFECT}. A second domain steward must approve; the maker cannot self-approve. Suspension
        changes recorded approval only, not an external system or the lifecycle.
      </p>
      {status.isError ? (
        <QueryProblem
          error={status.error}
          title="Approval status unavailable"
          onRetry={() => void status.refetch()}
        />
      ) : status.data === undefined ? (
        <LoadingState label="Loading approval status" rows={3} />
      ) : (
        <>
          <p>
            Stored approval:{" "}
            <StatusPill label={status.data.approval.state ?? "not_required"} tone="neutral" />
          </p>
          <p>
            Registration mode: <strong>{status.data.mode}</strong>
          </p>
          <DataTable
            label="Registration rule checks"
            rows={status.data.prerequisite_results}
            getRowId={(r) => r.check_id}
            columns={[
              { key: "rule", header: "Rule", render: (r) => r.check_id },
              { key: "status", header: "Result", render: (r) => r.status },
              { key: "mode", header: "Binding mode", render: (r) => bindingModes(r.detail) },
              {
                key: "evidence",
                header: "Evidence IDs",
                render: (r) => r.evidence_ids.join(", ") || "None",
              },
            ]}
          />
          {status.data.approval.audit_id ? <p>Audit ID: {status.data.approval.audit_id}</p> : null}
          {canPropose ? (
            <>
              <Field
                label="Suspension reason code"
                hint="A lowercase reason code, not interaction content."
              >
                <Input
                  value={reasonCode}
                  disabled={busy || openIntent}
                  onChange={(_e, d) => setReasonCode(d.value)}
                />
              </Field>
              <Field
                label="Suspension evidence ID"
                hint="Optional canonical evidence ID only; do not enter captured content."
              >
                <Input
                  value={evidenceId}
                  disabled={busy || openIntent}
                  onChange={(_e, d) => setEvidenceId(d.value)}
                />
              </Field>
              <Button
                disabled={
                  busy || openIntent || !["draft", "active"].includes(entity.lifecycle_status)
                }
                onClick={(e) => {
                  triggerRef.current = e.currentTarget;
                  void prepare("submit");
                }}
              >
                Submit for approval
              </Button>
              <Button
                disabled={busy || openIntent || !/^[a-z][a-z0-9_]{0,63}$/.test(reasonCode)}
                onClick={(e) => {
                  triggerRef.current = e.currentTarget;
                  void prepare("suspend");
                }}
              >
                Suspend agent version
              </Button>
            </>
          ) : (
            <p>Read only: action.propose is required in this domain.</p>
          )}
        </>
      )}
      {busy ? <p role="status">Preparing governed change…</p> : null}
      {current !== null ? (
        <>
          <p role="status">
            Intent status: {current.intent.state}. Stored approval changes only after verified
            execution.
          </p>
          {!dialogOpen && canPropose ? (
            <div ref={workflowRef} tabIndex={-1} role="group" aria-label="Approval workflow">
              <ActionWorkflow domainId={entity.domain_id} view={current} onView={setView} />
            </div>
          ) : null}
        </>
      ) : null}
      {error !== null && !dialogOpen ? (
        <div role="alert">
          Approval request failed ({error.code}). Refresh the status and retry; nothing is reported
          as executed.
        </div>
      ) : null}
      {dialogOpen && current !== null ? (
        <ChangeConfirmDialog
          open
          title={EFFECT}
          target={current.intent.target.canonical_id}
          version={current.intent.target_version}
          diff={[
            {
              field: "proposed_diff (exact JSON Patch)",
              before: `Target version ${current.intent.target_version}; test operations bind the prior lifecycle`,
              after: JSON.stringify(current.intent.proposed_diff),
            },
          ]}
          reasonMode="code"
          controls={
            <pre
              tabIndex={0}
              aria-label="Exact server-issued JSON Patch"
              data-testid="approval-exact-diff"
            >
              {JSON.stringify(current.intent.proposed_diff, null, 2)}
            </pre>
          }
          reasonNote="Exact server-issued JSON Patch. Confirmation requests maker-checker approval; it does not execute the change."
          submitting={confirm.isPending || reconciling}
          controlsValid={current.intent.state === "awaiting_confirmation"}
          error={error === null ? null : `Confirmation failed (${error.code}).`}
          triggerRef={triggerRef}
          onClose={close}
          onSubmit={() => void submit()}
        />
      ) : null}
    </Panel>
  );
}
