import { useMutation, type UseMutationResult } from "@tanstack/react-query";
import { createQueryHook, type ApiError } from "../../../api/index.js";
import { adminDownload, useAdminTransport, type AdminDownload } from "../../admin/shared/transport";
import { chargebackExportPath, chargebackPath } from "./paths";
import type { ChargebackMode, ChargebackResponse } from "./types";

export interface ChargebackParams {
  readonly domainId: string;
  readonly from: string;
  readonly to: string;
  readonly currency: string;
  readonly mode: ChargebackMode;
}

export const useChargeback = createQueryHook<ChargebackParams, ChargebackResponse>({
  key: "finops-chargeback",
  fetcher: (client, p, signal) =>
    client.get<ChargebackResponse>(
      chargebackPath(p.domainId),
      { from: p.from, to: p.to, currency: p.currency, mode: p.mode },
      signal,
    ),
});

export interface ExportVars extends ChargebackParams {
  readonly format: "csv" | "json";
}

/** The audited export, through the bearer-token download path; the caller saves the blob. */
export function useExportChargeback(): UseMutationResult<AdminDownload, ApiError, ExportVars> {
  const transport = useAdminTransport();
  return useMutation<AdminDownload, ApiError, ExportVars>({
    mutationFn: (v) =>
      adminDownload(
        transport,
        {
          path: chargebackExportPath(v.domainId),
          query: { from: v.from, to: v.to, currency: v.currency, mode: v.mode, format: v.format },
        },
        `cost-centers-${v.mode}.${v.format}`,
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

/** Inclusive UTC dates for a window of `days` ending on `today`. */
export function windowDates(today: Date, days: number): { from: string; to: string } {
  const end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()));
  const start = new Date(end.getTime() - (days - 1) * 86_400_000);
  const iso = (d: Date): string => d.toISOString().slice(0, 10);
  return { from: iso(start), to: iso(end) };
}
