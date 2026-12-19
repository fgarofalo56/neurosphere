/**
 * "Propose lineage push" panel on the customer labels page (PRP-121 item 5).
 *
 * API (services/api/openapi.json): the domain goes in the path, never in a query or body.
 * - GET  /api/v1/catalog/lineage-export/domains/{domain}/preview?target_system=&include_inferred=
 *   (data.read): the edges a push would write, the objects it would create, by name, and whether
 *   push-back is available here.
 * - POST /api/v1/catalog/lineage-export/domains/{domain}/drafts (action.propose): drafts a
 *   `lineage_push` intent. It needs approval by someone else and runs through the action executor.
 *
 * The preview loads only when asked. Nothing is written by this panel: the draft is an intent.
 */
import { Button, Checkbox, Field, Select } from "@fluentui/react-components";
import { useState, type ReactElement } from "react";
import { ConfirmedChange, type PendingChange } from "../notifications/ConfirmedChange";
import { QueryErrorState } from "../shared/AdminStates";
import { useAdminGet } from "../shared/transport";
import { systemName } from "./strings";

export const LINEAGE_EXPORT_API = "/api/v1/catalog/lineage-export";
export const LINEAGE_PREVIEW_KEY = "catalog-lineage-export-preview";

export type LineageSystem = "unity_catalog" | "purview";

export interface PushAvailability {
  readonly system: LineageSystem;
  readonly available: boolean;
  readonly reason: string | null;
}

export interface PreviewEdge {
  readonly source_id: string;
  readonly target_id: string;
  readonly relation_type: "reads" | "writes";
  readonly external_target_ref: string;
  readonly status: string;
  readonly evidence_count: number;
}

export interface LineagePreview {
  readonly domain_id: string;
  readonly target_system: LineageSystem;
  readonly include_inferred: boolean;
  readonly export_id: string | null;
  readonly digest: string | null;
  readonly edges: readonly PreviewEdge[];
  readonly planned: readonly { readonly kind: string; readonly name: string }[];
  readonly skipped: Readonly<Record<string, number>>;
  readonly truncated: boolean;
  readonly availability: PushAvailability;
}

function base(domain: string): string {
  return `${LINEAGE_EXPORT_API}/domains/${encodeURIComponent(domain)}`;
}

export const lineagePaths = {
  preview: (domain: string): string => `${base(domain)}/preview`,
  drafts: (domain: string): string => `${base(domain)}/drafts`,
};

const REASONS: Readonly<Record<string, string>> = {
  lineage_push_disabled: "lineage push is switched off in this deployment",
  unity_lineage_rest_unverified: "the Unity Catalog lineage API is not verified yet",
  unity_catalog_not_supported_in_government: "Unity Catalog is not available in Azure Government",
  lineage_push_unity_workspace_unconfigured: "no Databricks workspace is configured for push",
};

export function unavailableText(system: LineageSystem, reason: string | null): string {
  const why = reason === null ? "not configured" : (REASONS[reason] ?? reason);
  return `Push-back not available for ${systemName(system)}: ${why}.`;
}

function shortId(id: string): string {
  return id.split(":").pop() ?? id;
}

function Preview({
  domain,
  system,
  includeInferred,
}: {
  readonly domain: string;
  readonly system: LineageSystem;
  readonly includeInferred: boolean;
}): ReactElement {
  const query = useAdminGet<LineagePreview>(LINEAGE_PREVIEW_KEY, {
    path: lineagePaths.preview(domain),
    query: { target_system: system, include_inferred: includeInferred },
  });
  const [pending, setPending] = useState<PendingChange | null>(null);
  const [proposed, setProposed] = useState(false);
  if (query.isError) {
    return <QueryErrorState error={query.error} onRetry={() => void query.refetch()} />;
  }
  if (query.isPending) {
    return (
      <p aria-busy="true" data-testid="lineage-push-loading">
        Loading the export.
      </p>
    );
  }
  const preview = query.data.data;
  const exportId = preview.export_id;
  const propose = (): void => {
    if (exportId === null) return;
    setProposed(false);
    setPending({
      title: "Propose lineage push",
      target: `${systemName(system)} lineage export ${exportId}`,
      version: preview.digest ?? "",
      diff: [
        { field: "edges", before: "none", after: String(preview.edges.length) },
        { field: "objects to create", before: "none", after: String(preview.planned.length) },
      ],
      request: {
        method: "POST",
        path: lineagePaths.drafts(domain),
        body: {
          target_system: system,
          include_inferred: includeInferred,
          idempotency_key: `push-${exportId}`.slice(0, 128),
        },
      },
    });
  };
  return (
    <div data-testid="lineage-push-preview">
      {preview.availability.available ? null : (
        <p role="status" data-testid="lineage-push-unavailable">
          {unavailableText(preview.availability.system, preview.availability.reason)}
        </p>
      )}
      {exportId === null ? (
        <p data-testid="lineage-push-empty">
          No agent reads or writes a table with a {systemName(system)} reference in this domain.
        </p>
      ) : (
        <>
          <p data-testid="lineage-push-summary">
            {`${String(preview.edges.length)} edges, export ${exportId}`}
            {preview.truncated ? " (more edges than one push can carry)" : ""}
          </p>
          <ul aria-label="Edges to push" data-testid="lineage-push-edges">
            {preview.edges.map((e) => (
              <li key={`${e.source_id}|${e.relation_type}|${e.external_target_ref}`}>
                {`${shortId(e.source_id)} ${e.relation_type} ${e.external_target_ref} (${e.status})`}
              </li>
            ))}
          </ul>
          {preview.planned.length === 0 ? null : (
            <ul aria-label="Objects the push creates" data-testid="lineage-push-planned">
              {preview.planned.map((p) => (
                <li key={`${p.kind}|${p.name}`}>{`${p.kind}: ${p.name}`}</li>
              ))}
            </ul>
          )}
          <Button appearance="primary" onClick={propose}>
            Propose lineage push
          </Button>
        </>
      )}
      {proposed ? (
        <p role="status" data-testid="lineage-push-proposed">
          Proposed. The push waits for approval by someone else, then runs through the action
          executor.
        </p>
      ) : null}
      {pending === null ? null : (
        <ConfirmedChange
          change={pending}
          onClose={() => setPending(null)}
          onDone={() => {
            setPending(null);
            setProposed(true);
          }}
        />
      )}
    </div>
  );
}

/** Preview and propose pushing this domain's agent-to-data lineage to a customer catalog. */
export function LineagePushPanel({ domain }: { readonly domain: string }): ReactElement {
  const [system, setSystem] = useState<LineageSystem>("unity_catalog");
  const [includeInferred, setIncludeInferred] = useState(false);
  const [shown, setShown] = useState(false);
  return (
    <div data-testid="lineage-push-panel">
      <Field label="Target catalog">
        <Select
          value={system}
          onChange={(_, data) => {
            setSystem(data.value as LineageSystem);
            setShown(false);
          }}
        >
          <option value="unity_catalog">{systemName("unity_catalog")}</option>
          <option value="purview">{systemName("purview")}</option>
        </Select>
      </Field>
      <Checkbox
        label="Include inferred edges"
        checked={includeInferred}
        onChange={(_, data) => {
          setIncludeInferred(data.checked === true);
          setShown(false);
        }}
      />
      <Button onClick={() => setShown(true)}>Preview push</Button>
      {shown ? <Preview domain={domain} system={system} includeInferred={includeInferred} /> : null}
    </div>
  );
}
