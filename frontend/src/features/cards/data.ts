import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";
import { createQueryHook, useApiClient, type ApiError } from "../../api/index.js";
import { adminDownload, useAdminTransport, type AdminDownload } from "../admin/shared/transport";
import { cardPath, exportPath, fromEvaluationPath, recordsPath, type CardKind } from "./paths";
import type { CardView, RecordBody, SafetyRecord } from "./types";

export const CARD_KEYS = { card: "card-view" } as const;

export interface CardParams {
  readonly domainId: string;
  readonly kind: CardKind;
  readonly subject: string;
}

export const useCard = createQueryHook<CardParams, CardView>({
  key: CARD_KEYS.card,
  fetcher: (client, p, signal) =>
    client.get<CardView>(cardPath(p.domainId, p.kind, p.subject), undefined, signal),
});

export interface RecordVars {
  readonly domainId: string;
  readonly subject: string;
  readonly body: RecordBody;
}

export interface FromEvaluationVars {
  readonly domainId: string;
  readonly subject: string;
  readonly evaluationId: string;
}

function useInvalidating<TVars>(
  send: (client: ReturnType<typeof useApiClient>, vars: TVars) => Promise<SafetyRecord>,
): UseMutationResult<SafetyRecord, ApiError, TVars> {
  const client = useApiClient();
  const queryClient = useQueryClient();
  return useMutation<SafetyRecord, ApiError, TVars>({
    mutationFn: (vars) => send(client, vars),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: [CARD_KEYS.card] });
    },
  });
}

export function useRecordSafety(): UseMutationResult<SafetyRecord, ApiError, RecordVars> {
  return useInvalidating((client, v: RecordVars) =>
    client.post<SafetyRecord>(recordsPath(v.domainId, v.subject), v.body),
  );
}

export function useRecordFromEvaluation(): UseMutationResult<
  SafetyRecord,
  ApiError,
  FromEvaluationVars
> {
  return useInvalidating((client, v: FromEvaluationVars) =>
    client.post<SafetyRecord>(fromEvaluationPath(v.domainId, v.subject, v.evaluationId), {}),
  );
}

export interface ExportVars extends CardParams {
  readonly format: "json" | "markdown";
}

/** The audited export, through the bearer-token download path; the caller saves the blob. */
export function useExportCard(): UseMutationResult<AdminDownload, ApiError, ExportVars> {
  const transport = useAdminTransport();
  return useMutation<AdminDownload, ApiError, ExportVars>({
    mutationFn: (v) =>
      adminDownload(
        transport,
        { path: exportPath(v.domainId, v.kind, v.subject), query: { format: v.format } },
        v.format === "markdown" ? "card.md" : "card.json",
      ),
  });
}

export function saveBlob(download: AdminDownload): void {
  const url = URL.createObjectURL(download.blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = download.filename;
  anchor.click();
  URL.revokeObjectURL(url);
}
